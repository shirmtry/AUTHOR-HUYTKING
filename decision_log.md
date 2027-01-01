# Decisions

- 2027-01-01: Repository name remains AUTHOR-HUYTKING. Owner is discovered only from authorized D-drive credentials or the GitHub CLI environment. No account is guessed.
- 2027-01-01: Prediction reasons describe observable input, not private reasoning.
- 2027-01-01: New predictions can be wrong. Only observable postconditions count as successful execution. Regression input is labeled synthetic; a controlled desktop experiment is labeled sandbox_observed. Neither proves a real user's intent.
- 2027-01-01: Desktop mutations initially target the owned verification window. Closing unrelated applications and typing inferred commands would risk unsaved user data. Users may explicitly enable desktop scope in agent_config.json; unobservable postconditions remain failures.
- 2027-01-01: A command discovery operation resolved existing executable metadata on C. It was logged as CRITICAL. There was no C write or project mutation to roll back. No executable from that discovery is used. This historical event prevents claiming that every log has touched_c_drive=false.
- 2027-01-01: Windows PowerShell and system DLL loading are operating system operations. Application path guards cannot certify zero operating system disk access. Audit fields describe explicit managed file operations, not system-wide I/O.
- 2027-01-01: Runtime screenshots, desktop contents, credentials, binary tools, virtual environments and operational logs are excluded from Git. Learning records and regression cases remain versioned; records contain only bounded project context.
- 2027-01-01: A separate scheduler records a commit every 30 seconds; a separate worker retries each queued commit in order every five seconds. Missing credentials are reported without stopping observation.

- 2027-01-01: Live-loop validation found Windows venv launcher/interpreter PID differences, direct cursor reposition not reaching the hook in this session, foreground focus restrictions, and logical/physical DPI differences. Unique session IDs, native SendInput, owned-window AttachThreadInput and per-monitor DPI awareness fixed these issues; an actual global-hook to classifier to GUI callback run passed. Original regression cases were retained and resolved with replay evidence.
