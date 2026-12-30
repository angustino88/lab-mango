# Software feature architecture

Behavior and rules: [spec.md](spec.md).

```mermaid
flowchart LR
  beat[Celery beat] --> sync[sync_catalog]
  sync --> nuget[core.infrastructure.nuget] --> art[(Artifactory)]
  sync --> cat[(SoftwarePackage / SoftwareRelease)]
  agentput[PUT /agent/software] --> rec[record_agent_software] --> has[(AgentSoftware)]
  commands[features/commands] -->|public.py| res[resolve_install / ensure_ready / download_access]
  res --> cat
  res --> has
  api[operator reads] --> q[queries] --> cat
  q --> has
```

- **Direction:** `features/commands` uses `software/public.py`. This feature never imports `commands`, so there is no
  cycle; that is why the token hand-out, which needs the command's status, is a use case of `commands`.
- **Network:** only the scheduled sync talks to Artifactory from the server, outside any transaction. No request of a
  user waits for it.
- **Races:** syncs are serialized by the `SoftwareCatalogState` row; reports of one agent by its identity row;
  installations by `agent_command_one_open_per_agent`.
