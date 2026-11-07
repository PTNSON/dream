"""Operator writes and durable delivery to the process that owns an Engine."""
import asyncio

from langchain_core.messages import HumanMessage
from .storage import Store
from .storage.base import validate_id
from .graph_reader import _ConnectionPool
from .recovery import TaskControlConflict


def text(value, name='message'):
    if not isinstance(value, str) or not value.strip() or len(value)>10000 or '\x00' in value:
        raise ValueError(f'{name} must contain 1..10000 characters without NUL')
    return value.strip()


class TaskDirectives:
    def __init__(self, pool, task_id):
        self.pool, self.task_id = pool, task_id

    async def _task(self, con, work=False):
        validate_id(self.task_id, 'task_id')
        row = await con.fetchrow('SELECT status FROM explorations WHERE id=$1 AND NOT conversation_only FOR UPDATE', self.task_id)
        if not row:
            raise ValueError('task not found')
        if work:
            runtime = await con.fetchrow('SELECT phase,deadline_at,deadline_at<=clock_timestamp() AS expired FROM task_runtime WHERE exploration_id=$1', self.task_id)
            if not runtime or runtime['phase'] != 'ready':
                raise TaskControlConflict('start the task and wait for goal initialization before adding work')
            if runtime['expired'] or row['status'] == 'timeout':
                raise TaskControlConflict('task deadline expired; create a new task using this task as a source')
            if await con.fetchval('SELECT control_action FROM task_executions WHERE exploration_id=$1', self.task_id):
                # An acknowledged Pause is safe to resume; an active control drain is not.
                if await con.fetchval('SELECT state FROM task_executions WHERE exploration_id=$1', self.task_id) != 'paused':
                    raise TaskControlConflict('wait for task control to finish before adding work')
            await con.execute("UPDATE explorations SET status='open',updated_at=now() WHERE id=$1", self.task_id)
        return row

    async def _save(self, con, kind, payload, node_id=None, resume=False):
        directive_id = await con.fetchval('INSERT INTO task_directives(exploration_id,kind,node_id,payload,resume_requested) VALUES($1,$2,$3,$4,$5) RETURNING id',
                                         self.task_id, kind, node_id, payload, resume)
        if resume:
            from .task_manager import TaskQueue
            state = await con.fetchval('SELECT state FROM task_executions WHERE exploration_id=$1', self.task_id)
            if state not in ('running','queued'):
                await TaskQueue(self.pool)._enqueue(con, self.task_id, None, resume_paused=state=='paused')
        return {'directive_id': directive_id, 'state': 'pending', 'node_id': node_id}

    async def hint(self, message):
        message = text(message)
        async with self.pool.acquire() as con, con.transaction():
            await self._task(con)
            nid = await con.fetchval("INSERT INTO exploration_nodes(exploration_id,kind,state,payload) VALUES($1,'hint','active',$2) RETURNING id",
                                     self.task_id, {'type':'operator', 'text':message})
            return await self._save(con, 'hint', {'message':message}, nid)

    async def intent(self, summary, asset_ids=None, parent_ids=None, priority=9):
        summary = text(summary, 'summary')
        if type(priority) is not int or not 0<=priority<=10:
            raise ValueError('priority must be between 0 and 10')
        if asset_ids is not None and (not isinstance(asset_ids,list) or any(type(i) is not int or i<=0 for i in asset_ids)):
            raise ValueError('asset_ids must contain positive IDs')
        async with self.pool.acquire() as con, con.transaction():
            await self._task(con, work=True)
            store = Store(_ConnectionPool(con), self.task_id)
            # The existing task-scope validation applies, without inheriting any source scope.
            assets = await store._result_assets(con, 0, asset_ids)
            nid = await store.add_intent(summary, assets, parent_ids, priority)
            await con.execute("UPDATE exploration_nodes SET payload=payload || '{\"operator_one_off\":true}'::jsonb WHERE id=$1", nid)
            return await self._save(con, 'changed', {'message':f'Operator added intent #{nid}: {summary}'}, nid, True)

    async def goals(self, goals):
        if not isinstance(goals,list) or not 1<=len(goals)<=50:
            raise ValueError('goals must contain 1..50 final objectives')
        values = []
        for item in goals:
            if not isinstance(item,dict) or set(item)-{'text','vulnclass'}:
                raise ValueError('each goal requires text and optional vulnclass')
            values.append((text(item.get('text'),'goal'), str(item.get('vulnclass',''))[:200]))
        async with self.pool.acquire() as con, con.transaction():
            await self._task(con, work=True)
            store = Store(_ConnectionPool(con), self.task_id)
            ids = [await store.add_goal(value, category) for value, category in values]
            result = await self._save(con, 'changed', {'message':'Operator added final objectives', 'goal_ids':ids}, resume=True)
            return {**result, 'goal_ids':ids}

    async def constraints(self, constraints):
        if not isinstance(constraints,list) or not 1<=len(constraints)<=50:
            raise ValueError('constraints must contain 1..50 items')
        values = []
        for item in constraints:
            if not isinstance(item,dict) or item.get('type') not in ('allow','deny'):
                raise ValueError('constraint type must be allow or deny')
            values.append((item['type'], text(item.get('text'),'constraint'), str(item.get('reason',''))[:4000]))
        async with self.pool.acquire() as con, con.transaction():
            await self._task(con)
            store = Store(_ConnectionPool(con), self.task_id)
            ids = [await store.add_constraint(*item) for item in values]
            return await self._save(con, 'constraints', {'message':'Operator updated operating constraints', 'node_ids':ids})

    async def worker(self, intent_id, message, *, kill=False):
        validate_id(intent_id, 'intent_id'); message = text(message)
        async with self.pool.acquire() as con, con.transaction():
            await self._task(con)
            if not await con.fetchval("SELECT EXISTS(SELECT 1 FROM exploration_nodes WHERE id=$1 AND exploration_id=$2 AND kind='intent' AND state='running')", intent_id, self.task_id):
                raise ValueError('intent must be a running worker in this task')
            return await self._save(con, 'kill' if kill else 'steer', {'message':message}, intent_id)


async def worker_corrections(store, intent_id, messages):
    """Pull durable commands at the model boundary, not from an ephemeral RAM queue.

    Stable message IDs are persisted by the worker's synchronous checkpoint. Before
    that commit, a fresh process fetches the command again; after it, the message in
    restored state prevents duplicate insertion. `applied` means available for delivery,
    not that a model has acted on it. A kill remains effective across owner restarts.
    """
    async with store.pool.acquire() as con, con.transaction():
        rows = await con.fetch(
            "SELECT d.* FROM task_directives d JOIN exploration_nodes n ON n.id=d.node_id "
            "AND n.exploration_id=d.exploration_id WHERE d.exploration_id=$1 AND d.node_id=$2 "
            "AND n.kind='intent' AND n.state='running' AND d.kind IN ('steer','kill') "
            "AND d.state IN ('pending','applied') ORDER BY d.id FOR UPDATE OF d",
            store.exp_id, intent_id)
        if rows:
            await con.execute(
                "UPDATE task_directives SET state='applied',applied_at=now(), "
                "result='Worker command available; applied does not confirm execution' "
                "WHERE id=ANY($1::bigint[]) AND state='pending'", [r['id'] for r in rows])
    if any(row['kind']=='kill' for row in rows):
        raise asyncio.CancelledError('Operator requested this worker to stop')
    seen = {getattr(message, 'id', None) for message in messages}
    return [HumanMessage(
        id=f"operator-directive-{row['id']}",
        content=f"[Operator correction #{row['id']}] {row['payload']['message']}\n"
                "Adjust your next action for this intent accordingly.")
        for row in rows if f"operator-directive-{row['id']}" not in seen]


async def deliver(engine):
    """Commit durable availability before waking/cancelling in-memory consumers."""
    effects = []
    delivered = 0
    async with engine.store.pool.acquire() as con, con.transaction():
        rows = await con.fetch("SELECT * FROM task_directives WHERE exploration_id=$1 AND state='pending' ORDER BY id FOR UPDATE SKIP LOCKED LIMIT 100", engine.store.exp_id)
        for row in rows:
            result, state = 'planner notified', 'applied'
            if row['kind'] in ('steer','kill'):
                if row['node_id'] not in engine._work:
                    node = await con.fetchrow(
                        "SELECT state,payload FROM exploration_nodes WHERE id=$1 AND exploration_id=$2 AND kind='intent'",
                        row['node_id'], engine.store.exp_id)
                    if node and (node['state']=='running' or
                                 (node['state']=='open' and node['payload'].get('_resume_pending'))):
                        continue  # Recovery/claim has not installed the worker task yet.
                    result, state = 'worker is no longer running', 'rejected'
                else:
                    result = 'Worker command available; applied does not confirm execution'
                    if row['kind']=='kill':
                        effects.append(('kill', row, None))
            else:
                constraints = None
                if row['kind']=='constraints':
                    # Read on this connection; do not acquire a nested pool slot.
                    constraints = await Store(_ConnectionPool(con), engine.store.exp_id).constraint_block()
                effects.append(('notify', row, constraints))
            await con.execute('UPDATE task_directives SET state=$2,result=$3,applied_at=now() WHERE id=$1',row['id'],state,result)
            delivered += 1
    for effect, row, constraints in effects:
        message = row['payload'].get('message','')
        if effect=='kill':
            engine.kill_work(row['node_id'], message)
        else:
            if constraints is not None:
                engine._constraints = constraints
                for iid in engine._work:
                    engine._steer.setdefault(iid,[]).append(constraints)
            engine.notify({'kind':'operator', 'message':message, 'directive_id':row['id']})
    return delivered
