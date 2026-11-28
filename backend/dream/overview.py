"""Read-only dashboard snapshot. No model calls, task admission or graph writes."""
from __future__ import annotations

_TASKS = """
    SELECT e.id,e.goal,e.description,e.status,e.round_no,e.created_at,e.updated_at,
      CASE WHEN e.status <> 'open' THEN e.status
           WHEN q.state='running' AND q.control_action='pause' THEN 'pausing'
           WHEN q.state='running' AND q.control_action='stop' THEN 'stopping'
           WHEN q.state IN ('queued','running','paused','interrupted','failed') THEN q.state
           ELSE 'ready' END AS execution_state
    FROM explorations e LEFT JOIN task_executions q ON q.exploration_id=e.id
    WHERE NOT e.conversation_only
"""


class OverviewReads:
    def __init__(self, pool):
        self.pool = pool

    async def snapshot(self, days=30):
        if days not in (7, 30, 90, 180, 365):
            raise ValueError('invalid dashboard period')
        async with self.pool.acquire() as con, con.transaction(isolation='repeatable_read', readonly=True):
            generated_at = await con.fetchval('SELECT now()')
            states = await con.fetch('WITH tasks AS (' + _TASKS + ') '
                'SELECT execution_state AS state,count(*) AS count FROM tasks GROUP BY execution_state')
            state_counts = {row['state']: row['count'] for row in states}
            severity = await con.fetch("""
                SELECT CASE WHEN lower(n.payload->>'severity') IN ('critical','high','medium','low','info')
                       THEN lower(n.payload->>'severity') ELSE 'unrated' END AS severity,count(*) AS count
                FROM exploration_nodes n JOIN explorations e ON e.id=n.exploration_id
                WHERE NOT e.conversation_only AND n.kind='finding' AND n.state='confirmed'
                GROUP BY 1
            """)
            severities = {key: 0 for key in ('critical','high','medium','low','info','unrated')}
            severities.update({row['severity']: row['count'] for row in severity})
            exposure_types = [dict(row) for row in await con.fetch(
                'SELECT asset_type AS type,count(*) AS count FROM asm_exposures '
                'GROUP BY asset_type ORDER BY count(*) DESC,asset_type')]
            tool_calls = await con.fetchval("""
                SELECT count(*) FROM agent_events v JOIN agent_sessions s ON s.id=v.session_id
                JOIN explorations e ON e.id=s.exploration_id
                WHERE NOT e.conversation_only AND v.kind='tool_start'
            """)
            tasks = [dict(row) for row in await con.fetch('WITH tasks AS (' + _TASKS + ') ' + """
                SELECT t.*,
                  (SELECT count(*) FROM exploration_nodes n WHERE n.exploration_id=t.id AND n.kind='finding' AND n.state='confirmed') AS findings,
                  (SELECT count(*) FROM exploration_nodes n WHERE n.exploration_id=t.id AND n.kind='goal') AS goals_total,
                  (SELECT count(*) FROM exploration_nodes n WHERE n.exploration_id=t.id AND n.kind='goal' AND n.state='met') AS goals_met,
                  (SELECT count(*) FROM exploration_nodes n WHERE n.exploration_id=t.id AND n.kind='intent' AND n.state='running') AS in_flight,
                  COALESCE((SELECT max(a.created_at) FROM activity a WHERE a.exploration_id=t.id),t.updated_at) AS recent_activity
                FROM tasks t ORDER BY t.created_at DESC,t.id DESC LIMIT 8
            """)]
            findings = [dict(row) for row in await con.fetch("""
                SELECT n.id,n.exploration_id AS task_id,
                  COALESCE(NULLIF(n.payload->>'title',''),'Untitled finding') AS title,
                  CASE WHEN lower(n.payload->>'severity') IN ('critical','high','medium','low','info')
                       THEN lower(n.payload->>'severity') ELSE 'unrated' END AS severity,
                  left(COALESCE(n.payload->>'detail',n.payload->>'description',''),350) AS detail,
                  left(e.goal,180) AS task_goal,n.created_at
                FROM exploration_nodes n JOIN explorations e ON e.id=n.exploration_id
                WHERE NOT e.conversation_only AND n.kind='finding' AND n.state='confirmed'
                ORDER BY n.created_at DESC,n.id DESC LIMIT 5
            """)]
            activity = [dict(row) for row in await con.fetch("""
                SELECT a.id,a.exploration_id AS task_id,COALESCE(a.worker,'system') AS actor,
                  COALESCE(a.kind,'event') AS kind,left(COALESCE(a.summary,''),400) AS summary,a.created_at
                FROM activity a JOIN explorations e ON e.id=a.exploration_id
                WHERE NOT e.conversation_only ORDER BY a.created_at DESC,a.id DESC LIMIT 25
            """)]
            traffic_status = [dict(row) for row in await con.fetch("""
                SELECT CASE WHEN v.status BETWEEN 100 AND 599 THEN (v.status/100)::text || 'xx' ELSE 'Other' END AS label,
                       count(*) AS count
                FROM evidence v JOIN explorations e ON e.id=v.exploration_id
                WHERE NOT e.conversation_only GROUP BY 1 ORDER BY 1
            """)]
            from .overview_usage import recorded_usage
            token_usage = await recorded_usage(con, generated_at, days)
            profiles = await con.fetch('SELECT key,name,model FROM registry_profiles WHERE enabled ORDER BY key')
            worker_model = await con.fetchval("""SELECT p.model FROM registry_agents a
                JOIN registry_profiles p ON p.key=a.profile_key WHERE a.key='worker' AND a.enabled AND p.enabled""")
            pending_approvals = await con.fetchval("""
                SELECT count(*) FROM intercept_approvals WHERE status='pending' AND live_until > now()
                    AND (deadline IS NULL OR deadline > now())
            """)
            trend = [dict(row) for row in await con.fetch("""
                WITH clock AS (SELECT timezone('Asia/Ho_Chi_Minh',now())::date AS today),
                days AS (SELECT generate_series(today-($1::int-1),today,'1 day')::date AS day FROM clock),
                task_days AS (
                  SELECT timezone('Asia/Ho_Chi_Minh',created_at)::date AS day,count(*) AS count
                  FROM explorations WHERE NOT conversation_only
                    AND created_at >= ((SELECT min(day) FROM days)::timestamp AT TIME ZONE 'Asia/Ho_Chi_Minh')
                  GROUP BY 1
                ),finding_days AS (
                  SELECT timezone('Asia/Ho_Chi_Minh',n.created_at)::date AS day,count(*) AS count
                  FROM exploration_nodes n JOIN explorations e ON e.id=n.exploration_id
                  WHERE NOT e.conversation_only AND n.kind='finding' AND n.state='confirmed'
                    AND n.created_at >= ((SELECT min(day) FROM days)::timestamp AT TIME ZONE 'Asia/Ho_Chi_Minh')
                  GROUP BY 1
                )
                SELECT d.day,COALESCE(t.count,0) AS tasks,COALESCE(f.count,0) AS findings
                FROM days d LEFT JOIN task_days t USING(day) LEFT JOIN finding_days f USING(day) ORDER BY day
            """, days)]
        for records in (tasks, findings, activity):
            for record in records:
                for key in ('id', 'task_id'):
                    if key in record:
                        record[key] = str(record[key])
        from collections import Counter
        from .config import CONFIG
        return {
            'generated_at': generated_at, 'timezone': 'Asia/Ho_Chi_Minh', 'period_days': days,
            'summary': {
                'tasks_total': sum(state_counts.values()),
                'running_tasks': sum(state_counts.get(key,0) for key in ('running','pausing','stopping')),
                'queued_tasks': state_counts.get('queued',0), 'completed_tasks': state_counts.get('achieved',0),
                'findings_total': sum(severities.values()), 'critical_findings': severities['critical'],
                'high_findings': severities['high'], 'exposures_total': sum(row['count'] for row in exposure_types),
                'tool_calls': tool_calls,
                'traffic_total': sum(row['count'] for row in traffic_status),
            },
            'task_states': [{'state': key, 'count': value} for key,value in sorted(state_counts.items())],
            'severity': severities, 'exposure_types': exposure_types, 'trend': trend,
            'recent_tasks': tasks, 'recent_findings': findings, 'activity': activity,
            'activity_counts': dict(Counter(row['kind'] for row in activity)),
            'traffic_status': traffic_status, 'token_usage': token_usage,
            'system': {
                'profile_count': len(profiles), 'profiles_configured': bool(profiles),
                'traffic_capture_configured': CONFIG.proxy_enabled,
                'default_model': worker_model or CONFIG.model,
                'approvals_available': True, 'pending_approvals': pending_approvals,
            },
        }
