# Cloud image

Build from the repository root with `docker build -f docker/cloud/Dockerfile -t hermes-cloud:v0.23.5-candidate .`. The build runs the offline Gemini stream regression. When merging a stable tag, update the base tag and manifest digest together. The fork ships Chinese cloud prompt wording, a named CPA generateContent provider and a Python 3.11 tool environment. Use `python3.11 -m pip` for tools.

Use `gateway run --no-supervise` with `HERMES_RUN_AS_ROOT=1` and `HERMES_GATEWAY_NO_SUPERVISE=1` for a foreground root gateway. Profile supervisors continue to run as the upstream service user. Docker exec uses the upstream CLI shim; use `HERMES_DOCKER_EXEC_AS_ROOT=1` for an administrative CLI command. Supply provider URLs and key references through the mounted profile. No credentials belong in this repository.

The optional private service image adds the existing batch web app and tunnel startup definitions. To build it, pass the private directory containing just those two s6 service directories as the Docker build context, with `-f docker/cloud/Dockerfile.services`. Its services require the existing deployment mounts at runtime. Use the core cloud image for isolated root and relay smoke tests.

For an upgrade rehearsal use a separate data directory, a temporary writable project mount and a private API gateway. Validate UID and file operations through a gateway turn. For the Gemini regression check six read_file calls in one assistant turn and compare all six returned file contents. Verify a tool round trip on Anthropic too. Exercise a consistent database copy before any production cutover.
