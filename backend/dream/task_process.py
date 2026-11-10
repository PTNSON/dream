"""Private managed-task entry point. Arguments are IDs, never a shell command."""
from __future__ import annotations

import asyncio
import logging
import os
import signal
import sys
import uuid

from .config import CONFIG
from .recovery import TaskBusy
from .storage import Store, create_pool
from .task_manager import job_key

log = logging.getLogger('dream.task_process')
_CONTROL_QUERY_TIMEOUT = 3


async def _watch_control(connection, task_id, token, execution, hard_stop, grace_seconds, *, on_interrupt=None):
    while True:
        # The admission-lock connection is already reserved for this run. Borrowing
        # from the tool/checkpoint pool here can falsely cancel a healthy task when
        # concurrent worker calls occupy every pool slot for more than 3 seconds.
        async with asyncio.timeout(_CONTROL_QUERY_TIMEOUT):
            command = await connection.fetchrow('SELECT token,state,control_action FROM task_executions WHERE exploration_id=$1', task_id)
        if not command or command['token'] != token or command['state'] != 'running' or command['control_action']:
            action = command['control_action'] if command and command['token'] == token else None
            reason = (f'Task {action} requested by user.' if action in ('pause', 'stop')
                      else 'Managed task admission was revoked; no further work is allowed.')
            if on_interrupt is not None:
                on_interrupt(reason)
            if not execution.cancelling():
                execution.cancel(reason)
            # A process surviving API restart can drain/stop itself, without a
            # stored PID or a new scheduler holding an OS process handle.
            await asyncio.sleep(grace_seconds)
            if not execution.done() and hard_stop is not None:
                hard_stop()
            return
        await asyncio.sleep(0.1)


async def run_admitted(pool, task_id, token, *, execute=None, hard_stop=None, grace_seconds=12):
    if execute is None:
        from .main import execute_task
        execute = execute_task
    async with pool.acquire() as lock:
        if not await lock.fetchval('SELECT pg_try_advisory_lock(hashtextextended($1,0))', job_key(task_id)):
            return  # A duplicated process never executes or finalizes another run.
        parent = asyncio.current_task()
        connection_lost = False
        interruption_reason = None
        def lost(_):
            nonlocal connection_lost, interruption_reason
            connection_lost = True
            interruption_reason = 'Managed task admission database connection was lost; explicitly Start to resume.'
            log.error('task #%s admission database connection was lost', task_id)
            parent.cancel()
        lock.add_termination_listener(lost)
        try:
            async with lock.transaction():
                row = await lock.fetchrow(
                    'SELECT q.*,e.goal,e.description FROM task_executions q JOIN explorations e ON e.id=q.exploration_id '
                    "WHERE q.exploration_id=$1 AND q.token=$2 AND q.state='running' FOR UPDATE OF q", task_id, token)
            if row is None:
                return
            state, error = 'interrupted', 'Managed task was interrupted; explicitly Start to resume.'
            execution = asyncio.create_task(execute(Store(pool, task_id), row['goal'], row['description'] or '', workers=row['workers'],
                              resume=row['mode'] == 'resume', admission_token=token))
            def controlled(reason):
                nonlocal interruption_reason
                interruption_reason = reason
            watcher = asyncio.create_task(_watch_control(lock, task_id, token, execution, hard_stop, grace_seconds,
                                                        on_interrupt=controlled))
            def watch_done(watch):
                nonlocal interruption_reason
                if not watch.cancelled() and watch.exception() is not None:
                    failure = watch.exception()
                    interruption_reason = ('Managed task control monitor failed (' + type(failure).__name__ +
                                           '); explicitly Start to resume.')
                    log.error('task #%s control monitor failed; interrupting execution', task_id,
                              exc_info=(type(failure), failure, failure.__traceback__))
                    if not execution.cancelling():
                        execution.cancel()  # Losing the control channel must not leave testing unattended.
            watcher.add_done_callback(watch_done)
            try:
                await execution
                async with pool.acquire() as con:
                    status = await con.fetchval('SELECT status FROM explorations WHERE id=$1', task_id)
                if status != 'open':
                    state, error = 'completed', None
            except TaskBusy:
                state, error = 'queued', None  # Auxiliary chat/reporter won ownership. Keep FIFO ticket.
            except asyncio.CancelledError:
                error = interruption_reason or error
                log.warning('task #%s execution cancelled: %s', task_id, error)
                raise
            except Exception:
                state, error = 'failed', 'Task execution failed; inspect the task process and agent logs.'
                log.exception('task #%s failed', task_id)
            finally:
                watcher.cancel()
                await asyncio.gather(watcher, return_exceptions=True)
                async def finish():
                    async with pool.acquire() as con:
                        await con.execute(
                            'UPDATE task_executions SET state=$3,error=$4,ended_at=CASE WHEN $3=\'queued\' THEN NULL ELSE clock_timestamp() END '
                            "WHERE exploration_id=$1 AND token=$2 AND state='running' AND control_action IS NULL", task_id, token, state, error)
                await asyncio.wait_for(asyncio.shield(finish()), 5)
        finally:
            # Pool proxies are invalidated immediately when their backend dies.
            # The termination callback has already removed their listeners then.
            if not connection_lost:
                lock.remove_termination_listener(lost)
                await lock.fetchval('SELECT pg_advisory_unlock(hashtextextended($1,0))', job_key(task_id))


async def amain(task_id, token):
    # Managed execution is noninteractive. In approve mode the Guard's default
    # denies commands without an approver; no stdin prompt or implicit approval.
    from .agent_logging import configure_trace
    configure_trace(CONFIG.trace_agents)
    pool = await create_pool(CONFIG.pg_dsn)
    task = asyncio.current_task()
    loop = asyncio.get_running_loop()
    previous = None
    if os.name != 'nt':
        previous = signal.getsignal(signal.SIGTERM)
        loop.add_signal_handler(signal.SIGTERM, task.cancel)
    try:
        await run_admitted(pool, task_id, token, hard_stop=_hard_stop)
    finally:
        if os.name != 'nt':
            loop.remove_signal_handler(signal.SIGTERM)
            signal.signal(signal.SIGTERM, previous)
        await pool.close()


def _hard_stop():
    # Called only in the private subprocess entry point after cooperative drain.
    if os.name != 'nt' and os.getpgrp() == os.getpid():
        os.killpg(os.getpid(), signal.SIGKILL)
    os._exit(75)  # Windows closes the private Job handle and its descendants.


def main():
    if os.name == 'nt':
        from ._windows_command import join_command_job
        command_job = join_command_job()  # Keep private kill-on-close handle alive until exit.
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(name)s: %(message)s')
    try:
        asyncio.run(amain(int(sys.argv[1]), uuid.UUID(sys.argv[2])))
    except asyncio.CancelledError:
        pass


if __name__ == '__main__':
    main()
