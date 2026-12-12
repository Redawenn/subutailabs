"""LIVE subsystem embedded in the worker (NOT Docker; same pattern as preview_handler).

- shared_live_data_hub : process-singleton SHARED data hub (ref-counted feed +
  asyncio fan-out). Each (symbol, tf, source-group) bar is produced ONCE and
  distributed to all sessions -> NO separate feed per user.
- live_session_supervisor : forward pipeline + heartbeat + event publishing of a single session.
- live_session_manager : listens to live.control.v1 and manages session supervisors.

Set up and torn down inside WorkerRuntime.start()/stop().
"""
