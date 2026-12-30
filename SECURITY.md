# Security

## Reporting a problem

Report a security problem through GitHub's private vulnerability reporting:
<https://github.com/alfofire2/red-lite/security/advisories/new> (the repository's Security tab, "Report a
vulnerability"). Do not open a public issue for it. Say which version (`redlite --version`), which command or server,
and how to reproduce it. No response time is promised.

## What runs with what rights

- `redlite serve`, `redlite-server` and `redlite-qwen4-server` listen on 127.0.0.1 unless `--host` says otherwise. The
  native servers speak plain HTTP: do not expose a server to a network you do not trust.
- On `redlite-server` and `redlite-qwen4-server`, `--api-key-file FILE` makes every request but the health check
  (`GET /health`, `/v1/health`) need the key. llama-server, which `redlite serve MODEL` and `redlite serve --qwen4` run
  without `--native`, takes the same file and also leaves its web UI pages open without the key. The launcher's ssd-cpu
  engine takes no key. Without a key file, anyone who reaches the port can use the model.
- Without a key file, the native servers (from release 0.12.0) refuse with a 403 a request that carries the `Origin`
  of a web page not served from this Mac. Other programs on the Mac still reach the port: use a key file on 127.0.0.1
  too if that matters to you. llama-server is not covered by this check.
- `redlite serve --qwen4 --native` refuses a non-loopback `--host` without a key, also when `--host` is passed after
  `--engine-args`, and so does `redlite service install`. The other `redlite serve` modes only print a warning.
- `redlite delegate` lets the local model edit files and run commands through pi, with your user's rights. `--cwd`
  is where it starts, not a sandbox: its commands can read and change anything your user can.
- llama.cpp, pi and the models that others publish are third-party: report their problems to their projects.
