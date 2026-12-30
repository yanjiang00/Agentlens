"""Fixed, non-interactive CLI profiles for opt-in dashboard launches."""

import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from . import platforms
from .storage import store_paths
from .workspace import DIR_FLAGS, Refused


PROFILES = {
    "codex": ("Codex", ("exec", "--ephemeral", "--sandbox", "workspace-write")),
    "claude": ("Claude Code", ("--no-session-persistence", "-p")),
    "gemini": ("Gemini CLI", ("-p",)),
}


@dataclass(frozen=True)
class Project:
    path: Path
    identity: os.stat_result

    def check(self, path, root):
        if path != self.path or not os.path.samestat(self.identity, os.fstat(root)):
            raise Refused("Approved workspace changed. Restart the service to approve it again.")


@dataclass(frozen=True)
class Program:
    path: Path
    identity: os.stat_result
    entry: Path

    @property
    def node_script(self):
        return self.path.suffix in {".js", ".cjs", ".mjs"}

    def check(self):
        try:
            current = self.path.lstat()
        except OSError as exc:
            raise Refused("Agent executable unavailable. Restart the service after installation.") from exc
        if (not os.path.samestat(current, self.identity)
                or current.st_ctime_ns != self.identity.st_ctime_ns
                or not os.access(self.path, os.X_OK)):
            raise Refused("Agent executable changed. Restart the service to detect it again.")


class Launchers:
    def __init__(self, data, stack, workspaces=(), overrides=(), *, match_node_scripts=False):
        if match_node_scripts and not platforms.LINUX:
            raise Refused("--match-node-scripts is only available on Linux")
        self.projects = {}
        for workspace in workspaces:
            path, _ = store_paths(workspace, data)
            # Keep deleted directories' inodes from being reused during this grant.
            if str(path) not in self.projects:
                root = os.open(path, DIR_FLAGS)
                stack.callback(os.close, root)
                self.projects[str(path)] = Project(path, os.fstat(root))

        explicit = {}
        for value in overrides:
            key, _, name = value.partition("=")
            if key not in PROFILES or key in explicit or not Path(name).is_absolute():
                raise Refused("Use --agent-path NAME=/absolute/executable once per codex, claude or gemini")
            explicit[key] = name

        # Ignore relative PATH entries. Discovery must never run a candidate.
        search = os.pathsep.join(p for p in os.get_exec_path() if os.path.isabs(p))
        excluded = [Path(data).expanduser().resolve(), *(p.path for p in self.projects.values())]

        def find(key):
            candidate = explicit.get(key) or shutil.which(key, path=search)
            if not candidate:
                return None
            path = Path(candidate).resolve()
            if (not path.is_file() or not os.access(path, os.X_OK)
                    or any(platforms.within(path, folder) for folder in excluded)):
                if key in explicit:
                    raise Refused(f"Expected an executable outside the workspace and store for {key}")
                return None
            return Program(path, path.stat(), Path(candidate))

        self.programs = {key: program for key in PROFILES if (program := find(key))}
        self.node = find("node") if match_node_scripts else None
        if match_node_scripts and not self.node:
            raise Refused("--match-node-scripts requires node on an absolute PATH outside approved workspaces and storage")
        if self.node and any(os.path.samestat(p.identity, self.node.identity) for p in self.programs.values()):
            raise Refused("Register the CLI entry script instead of the Node runtime")

    def catalog(self):
        return {
            "agents": [
                {"id": key, "name": name,
                 "path": str(self.programs[key].path) if key in self.programs else None}
                for key, (name, _) in PROFILES.items()
            ],
            "workspaces": list(self.projects),
            "capabilities": {"pause": platforms.LINUX, "discovery": platforms.LINUX},
            "node_scripts": [PROFILES[key][0] for key, program in self.programs.items()
                             if program.node_script] if self.node else None,
        }

    def prepare(self, agent, workspace, prompt):
        project = self.projects.get(workspace)
        program = self.programs.get(agent)
        if not project or not program:
            raise Refused("Select an available agent and an approved workspace")
        if not prompt.strip() or prompt.lstrip().startswith("-") or "\0" in prompt:
            raise Refused("Provide a task that does not start with a dash or contain a null byte")
        program.check()
        name, args = PROFILES[agent]
        return project, program, name, [str(program.path), *args, prompt]
