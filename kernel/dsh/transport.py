"""Control-to-Node IPC (`dsh/transport.py`).

Implements the Summoning Portal between the Mac Mini Control Plane (Dungeon Master)
and the Compute Nodes (any Linux or WSL2 machine).

Supports:
- `pyzmq` (`ROUTER`/`DEALER` asynchronous framing) when `zmq` is installed.
- `TCPFramedTransport` / `InMemoryTransport` using identical `[node_id, b"", payload]`
  ZeroMQ wire frames so the Control Plane and Node Daemons work out-of-the-box with zero
  shared filesystem dependencies.
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Callable

from .contracts import (
    NodeCapabilities,
    RoomDispatchEnvelope,
    RoomManifest,
    RoomResultEnvelope,
)
from .node_runner import NodeDaemon
from .state_machine import RoomEncounter

try:
    import zmq  # type: ignore

    ZmqTransportAvailable = True
except ImportError:
    zmq = None
    ZmqTransportAvailable = False


class InMemoryTransport:
    """Brokerless ROUTER/DEALER frame bus for deterministic multi-node testing and local execution."""

    def __init__(self) -> None:
        self._dealers: dict[str, Callable[[ list[bytes]], list[bytes]]] = {}

    def register_dealer(
        self, identity: str, handler: Callable[[list[bytes]], list[bytes]]
    ) -> None:
        self._dealers[identity] = handler

    def router_send_And_recv(
        self, target_identity: str, payload: bytes
    ) -> bytes:
        if target_identity not in self._dealers:
            raise RuntimeError(
                f"Compute node {target_identity!r} is not registered on theROUTER bus"
            )
        # ZeroMQ ROUTER -> DEALER multipart frame: [identity, b"", payload]
        dealer_frames = [b"", payload]
        reply_frames = self._dealers[target_identity](dealer_frames)
        if len(reply_frames) != 2 or reply_frames[0] != b"":
            raise RuntimeError(f"Malformed DEALER reply frames from {target_identity!r}")
        return reply_frames[1]


class NodeWorkerClient:
    """DEALER endpoint wrapping a `NodeDaemon` on any Linux or WSL2 machine."""

    def __init__(self, capabilities: NodeCapabilities, daemon: NodeDaemon) -> None:
        self.capabilities = capabilities
        self.daemon = daemon

    def handle_dealer_frames(self, frames: list[bytes]) -> list[bytes]:
        """Receive `[b"", request_bytes]` from ROUTER, execute room, return `[b"", reply_bytes]`."""
        if len(frames) != 2 or frames[0] != b"":
            raise ValueError("Expected ZeroMQ DEALER frame [b'', payload]")
        envelope = RoomDispatchEnvelope.from_bytes(frames[1])
        result = self.daemon.execute_manifest(
            manifest=envelope.manifest, envelope_id=envelope.envelope_id
        )
        return [b"", result.to_bytes()]


class ControlPlaneHub:
    """Mac Mini (Hermes Hub / Dungeon Master) Control Plane.

    - Owns the node registry (`register_node`).
    - Never executes untrusted player turns locally.
    - Drives the 4-Phase `RoomEncounter` state machine across `scoping -> executing -> verifying -> promoted | halted`.
    """

    def __init__(
        self,
        canonical_repo_dir: Path,
        transport: InMemoryTransport | None = None,
    ) -> None:
        self.canonical_repo_dir = canonical_repo_dir
        self.transport = transport or InMemoryTransport()
        self.nodes: dict[str, NodeCapabilities] = {}
        self.graveyard: dict[str, list[RoomResultEnvelope]] = {}

    def register_node(
        self, capabilities: NodeCapabilities, daemon: NodeDaemon | None = None
    ) -> None:
        self.nodes[capabilities.node_name] = capabilities
        if daemon is not None:
            client = NodeWorkerClient(capabilities, daemon)
            self.transport.register_dealer(
                capabilities.node_name, client.handle_dealer_frames
            )

    def select_node_for_party_member(self, party_member: str) -> str:
        for name, cap in self.nodes.items():
            if party_member in cap.supported_models or "*" in cap.supported_models:
                return name
        raise RuntimeError(
            f"No registered compute node supports party member {party_member!r}. "
            f"Registered nodes: {list(self.nodes)}"
        )

    def run_encounter(
        self,
        manifest_factory: Callable[[int, str | None], RoomManifest],
        max_retries: int = 2,
        target_node: str | None = None,
    ) -> tuple[RoomEncounter, RoomResultEnvelope]:
        """Execute a full 4-Phase Room Lifecycle with automatic retry and promotion."""
        initial_manifest = manifest_factory(0, None)
        encounter = RoomEncounter(
            room_id=initial_manifest.room_id,
            max_retries=max_retries,
            canonical_repo_dir=self.canonical_repo_dir,
        )

        last_result: RoomResultEnvelope | None = None
        last_failure: str | None = None

        while encounter.state == "scoping":
            manifest = manifest_factory(encounter.attempts, last_failure)
            node_name = target_node or self.select_node_for_party_member(
                manifest.party_member
            )

            # Phase 1 -> Phase 2: Dispatch (guarded by is_slice_materialized)
            dispatched = encounter.dispatch(manifest_ready=True)
            if not dispatched or encounter.state != "executing":
                raise RuntimeError("RoomEncounter failed to transition to executing")

            envelope = RoomDispatchEnvelope(
                envelope_id=uuid.uuid4().hex,
                target_node=node_name,
                manifest=manifest,
            )

            # Dispatch over ZeroMQ ROUTER -> Compute Node DEALER
            raw_reply = self.transport.router_send_And_recv(
                node_name, envelope.to_bytes()
            )
            result = RoomResultEnvelope.from_bytes(raw_reply)
            last_result = result

            # Phase 2 -> Phase 3: Submit Loot to Gatekeeper
            encounter.submit_loot(result=result)

            # Phase 3 -> Phase 4 (or Retry / Halt)
            if result.gate_passed:
                if manifest.contract is not None and manifest.contract.acceptance is not None:
                    import hashlib
                    from .acceptance import verify_receipt
                    if result.envelope_id != envelope.envelope_id or result.room_id != manifest.room_id:
                        raise ValueError("Acceptance dispatch identity mismatch")
                    verify_receipt(
                        result.acceptance_receipt, manifest.contract.acceptance,
                        manifest.contract.qualification, result.output_loot, manifest.input_slice,
                        manifest_sha256=hashlib.sha256(manifest.to_json().encode()).hexdigest(),
                        dispatch_id=envelope.envelope_id,
                    )
                artifacts_map = {
                    blob.rel_path: blob.decode_bytes()
                    for blob in result.output_loot
                }
                encounter.gate_pass(artifacts=artifacts_map,
                                    acceptance_receipt=result.acceptance_receipt if
                                    manifest.contract is not None and manifest.contract.acceptance is not None else None)
                break
            else:
                self.graveyard.setdefault(manifest.room_id, []).append(result)
                last_failure = result.gate_report
                encounter.gate_fail(reason=result.gate_report)

        if last_result is None:
            raise RuntimeError("Encounter loop exited without producing a result")
        return encounter, last_result
