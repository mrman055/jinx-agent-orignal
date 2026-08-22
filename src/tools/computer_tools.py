"""Permissioned local computer tools for Jinx (mixin)."""

from __future__ import annotations

import logging

from livekit.agents import RunContext, function_tool

from src.computer import ops as computer_ops

logger = logging.getLogger("agent-Jinx_3932")


class ComputerToolsMixin:
    """Allowlisted local file/app tools. Disabled unless env opts in."""

    @function_tool
    async def jinx_list_allowed_computer_roots(
        self,
        context: RunContext,
    ) -> str:
        """List folders Jinx is allowed to access on this machine."""

        return computer_ops.list_allowed_roots()

    @function_tool
    async def jinx_list_directory(
        self,
        context: RunContext,
        path: str,
    ) -> str:
        """
        List files in an allowlisted local folder.

        Only works when JINX_COMPUTER_ENABLED is on and the path is inside
        JINX_ALLOWED_PATHS.
        """

        logger.info("[Jinx Computer] list %s", path)
        return computer_ops.list_directory(path)

    @function_tool
    async def jinx_read_local_file(
        self,
        context: RunContext,
        path: str,
    ) -> str:
        """
        Read a small plain-text file from an allowlisted folder.

        Sensitive filenames (for example .env, keys) are blocked.
        """

        logger.info("[Jinx Computer] read %s", path)
        return computer_ops.read_text_file(path)

    @function_tool
    async def jinx_open_local_path(
        self,
        context: RunContext,
        path: str,
    ) -> str:
        """
        Open an allowlisted local file or folder with the OS default app.

        Requires safety confirmation before opening.
        """

        gate = getattr(self, "_action_gate", None)
        if gate is not None:
            block = gate.require_confirmation(
                "jinx_open_local_path",
                {"path": path},
            )
            if block is not None:
                return block

        result = computer_ops.open_path(path)
        if gate is not None and result.lower().startswith("opened"):
            gate._audit_log("executed", "jinx_open_local_path", {"path": path})
        return result

    @function_tool
    async def jinx_open_allowed_app(
        self,
        context: RunContext,
        app_name: str,
    ) -> str:
        """
        Open an application from JINX_ALLOWED_APPS only.

        Requires safety confirmation before launching.
        """

        gate = getattr(self, "_action_gate", None)
        if gate is not None:
            block = gate.require_confirmation(
                "jinx_open_allowed_app",
                {"app_name": app_name},
            )
            if block is not None:
                return block

        result = computer_ops.open_allowed_app(app_name)
        if gate is not None and result.lower().startswith("opened"):
            gate._audit_log(
                "executed",
                "jinx_open_allowed_app",
                {"app_name": app_name},
            )
        return result

    def _confirm(self, name: str, arguments: dict) -> str | None:
        gate = getattr(self, "_action_gate", None)
        if gate is None:
            return None
        return gate.require_confirmation(name, arguments)

    @function_tool
    async def jinx_copy_local_path(
        self,
        context: RunContext,
        source: str,
        destination: str,
    ) -> str:
        """
        Copy a file or folder inside allowlisted PC folders, including
        from one registered drive to another.

        Requires confirmation. Tell Vander when it is done.
        """

        arguments = {"source": source, "destination": destination}
        block = self._confirm("jinx_copy_local_path", arguments)
        if block is not None:
            return block
        logger.info("[Jinx Computer] copy %s -> %s", source, destination)
        result = computer_ops.copy_path(source, destination)
        gate = getattr(self, "_action_gate", None)
        if gate is not None and result.lower().startswith("done"):
            gate._audit_log("executed", "jinx_copy_local_path", arguments)
        return result

    @function_tool
    async def jinx_move_local_path(
        self,
        context: RunContext,
        source: str,
        destination: str,
    ) -> str:
        """
        Move a file or folder between allowlisted folders or drives.

        Requires confirmation. Tell Vander when it is done.
        """

        arguments = {"source": source, "destination": destination}
        block = self._confirm("jinx_move_local_path", arguments)
        if block is not None:
            return block
        logger.info("[Jinx Computer] move %s -> %s", source, destination)
        result = computer_ops.move_path(source, destination)
        gate = getattr(self, "_action_gate", None)
        if gate is not None and result.lower().startswith("done"):
            gate._audit_log("executed", "jinx_move_local_path", arguments)
        return result

    @function_tool
    async def jinx_delete_local_path(
        self,
        context: RunContext,
        path: str,
    ) -> str:
        """
        Delete an allowlisted file or folder. Cannot delete the root
        folders themselves. Requires confirmation. Tell Vander when done.
        """

        arguments = {"path": path}
        block = self._confirm("jinx_delete_local_path", arguments)
        if block is not None:
            return block
        logger.info("[Jinx Computer] delete %s", path)
        result = computer_ops.delete_path(path)
        gate = getattr(self, "_action_gate", None)
        if gate is not None and result.lower().startswith("done"):
            gate._audit_log("executed", "jinx_delete_local_path", arguments)
        return result

    @function_tool
    async def jinx_rename_local_path(
        self,
        context: RunContext,
        path: str,
        new_name: str,
    ) -> str:
        """
        Rename an allowlisted file or folder. new_name is the new name only,
        not a full path. Requires confirmation. Tell Vander when done.
        """

        arguments = {"path": path, "new_name": new_name}
        block = self._confirm("jinx_rename_local_path", arguments)
        if block is not None:
            return block
        logger.info("[Jinx Computer] rename %s -> %s", path, new_name)
        result = computer_ops.rename_path(path, new_name)
        gate = getattr(self, "_action_gate", None)
        if gate is not None and result.lower().startswith("done"):
            gate._audit_log("executed", "jinx_rename_local_path", arguments)
        return result
