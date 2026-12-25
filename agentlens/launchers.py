"""Fixed, non-interactive CLI profiles for opt-in dashboard launches."""

import os
import shutil
from dataclasses import dataclass
from pathlib import Path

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
    def __init__(self, data, stack, workspaces=(), overrides=()):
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
        self.programs = {}
        for key in PROFILES:
            candidate = explicit.get(key) or shutil.which(key, path=search)
            if not candidate:
                continue
            path = Path(candidate).resolve()
            if (not path.is_file() or not os.access(path, os.X_OK)
                    or any(path.is_relative_to(folder) for folder in excluded)):
                if key in explicit:
                    raise Refused(f"Expected an executable outside the workspace and store for {key}")
                continue
            self.programs[key] = Program(path, path.stat())

    def catalog(self):
        return {
            "agents": [
                {"id": key, "name": name,
                 "path": str(self.programs[key].path) if key in self.programs else None}
                for key, (name, _) in PROFILES.items()
            ],
            "workspaces": list(self.projects),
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
