# FUSION

FUSION synthesizes missing fold/unfold annotations for Viper-based verification.
Given a verification failure, it generates candidate annotation sequences from failure-local state and a predicate dependency graph, then repeatedly re-verifies until success or until the attempt budget is exhausted.

This artifact exposes FUSION through a Gobra integration.

This artifact supports two experiment modes:

- `ours`: the graph-based repair mode described in the paper
- `baseline`: a local 1-step enumerative baseline

## Workflow Overview

![FUSION workflow](readme/workflow.png)

## Recommended: Running via Docker

We recommend running the artifact via Docker.
The Docker image already builds Gobra and packages the repository in the expected runtime layout.

### Expected artifact layout

The Dockerfile expects an artifact root directory with this layout:

```text
artifact-root/
  dockerfile/
    Dockerfile
  fusion/
    ... repository contents ...
```

In other words, run the Docker build from the directory that contains both `dockerfile/` and `fusion/`.

### Build the image

From `artifact-root/`:

```bash
docker build -t fusion -f dockerfile/Dockerfile .
```

### Start the container

```bash
docker run -it fusion
```

Inside the container, the repository is located at:

```bash
/workspace/fusion
```

The Docker image already runs `sbt compile` and `sbt assembly` during build, so no additional Gobra build step is needed inside the container unless you modify the code.

## Reproducing the Paper Results

This section will describe how to reproduce the main evaluation results reported in the paper.
We will add the exact reproduction scripts and commands later.

Planned contents:

- reproducing the main `ours` vs. `baseline` evaluation on VerifiedSCION
- reproducing success-rate and timing numbers under the paper's attempt budgets
- reproducing the benchmark grouping/statistics used in the evaluation
- output locations and how to inspect generated logs and artifacts

## Running Synthesis for a Single Function

The current artifact provides a single-target mode for Gobra inputs.
This mode is driven by:

- a Gobra command template JSON passed via `--gobra-config`
- a concrete function target passed via `--target /abs/path/file.go@line`

### Example command

The repository includes a tiny Gobra example config at:

- [`src/config/example.fusion.config.json`](src/config/example.fusion.config.json)

and a small Gobra example program at:

- [`src/example/example.go`](src/example/example.go)

The function `foo` starts at line `10`.

Inside the Docker container:

```bash
cd /workspace/fusion
python src/fusion_gobra.py \
  --gobra-config src/config/example.fusion.config.json \
  --target /workspace/fusion/src/example/example.go@10 \
  --mode ours
```

On success, `target` mode preserves the repaired final file state in the target file.
All intermediate logs and artifacts are still written under:

```text
output/experiments/session_*/
```

### Config file format

A config file is a JSON object with a Gobra command template.
Example:

```json
{
  "name": "example-no-folds",
  "command": "java -Xss1g -Xmx4g -jar gobra/target/scala-2.13/gobra.jar -i __TARGET__ -I . --onlyFilesWithHeader -m github.com/example/fusion/example --experimentalFriendClauses"
}
```

Rules:

- `command` is required
- `__TARGET__` must appear exactly once
- `__TARGET__` must be the first input immediately after `-i`
- the rest of the Gobra command can be customized as needed for the target project

## Parameters for Single-Target Use

The following parameters are the main ones for single-target tool use.

### Input selection

- `--gobra-config PATH`
  - selects single-target config mode
  - used for arbitrary Gobra targets

### Target scope

- `--target /abs/path/file.go@line`
  - run a single target function
  - required for `--gobra-config`

### Repair mode

- `--mode ours`
  - graph-based repair mode
- `--mode baseline`
  - local 1-step enumerative baseline

Default:

```text
--mode ours
```

### Attempt budget and candidate limits

- `--max-attempts`
  - maximum verification attempts per function
  - default: `20`
- `--path-max-depth`
  - tryFold graph path depth bound
  - default: `3`
- `--max-children-per-failure`
  - maximum number of children expanded from one failed state
  - default: `64`
- `--max-concrete-per-path`
  - maximum number of concrete candidates materialized per path
  - default: `5`

### Gobra/Viper counterexample configuration

- `--mce-mode {off,on,od}`
  - default: `od`
- `--counterexample {off,native,variables,mapped}`
  - default: `off`
  - if not `off`, FUSION forces `mceMode=on`

### Runtime configuration

- `--timeout-sec`
  - per-attempt timeout in seconds
  - default: `180`
- `--kill-z3-on-task-start {true,false}`
  - whether to run `pkill -f '(^|/)z3($| )'` before each target task
  - default: `false`
- `--output-root`
  - root directory for session logs and artifacts
  - default: `output/experiments`
- `--keep-temp-states`
  - keep extra intermediate state snapshots for debugging

## Local Execution Guide

If you prefer not to use Docker, you can run FUSION locally.

### Required tools

The current setup assumes the following tools are available:

- Java 17
- `sbt`
- Python 3
- `z3`
- `.NET` + `Boogie`

The Dockerfile is the most reliable reference environment.

### Build Gobra locally

From the repository root:

```bash
cd gobra
sbt compile
sbt assembly
cd ..
```

### Run the example locally

```bash
cd /path/to/fusion
python src/fusion_gobra.py \
  --gobra-config src/config/example.fusion.config.json \
  --target /path/to/fusion/src/example/example.go@10 \
  --mode ours
```

If your machine suffers from lingering Z3 processes, you may want to enable:

```bash
--kill-z3-on-task-start true
```

## Output Structure

Each run creates a new session directory under:

```text
output/experiments/session_*/
```

Typical artifacts include:

- `run.log`: high-level progress log
- `session_config.json`: session-wide configuration
- per-target directories containing:
  - verification logs
  - tryFold state/graph/path JSON files
  - source snapshots for each attempt
  - summary JSON files

## Notes on the Included Benchmarks and Tool Base

This artifact is based on the following upstream revisions:

- VerifiedSCION commit `c0b70a6`
  - <https://github.com/viperproject/VerifiedSCION/tree/c0b70a6>
- Gobra commit `9a386be`
  - <https://github.com/viperproject/gobra/tree/9a386be>

The current repository contains the FUSION-specific extensions on top of those bases.
