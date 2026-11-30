"""Dungeon OS (dsh): Ephemeral Bounded-Context Room Isolation."""

from .contracts import (
    ArtifactBlob,
    NodeCapabilities,
    RoomContract,
    RoomDispatchEnvelope,
    RoomManifest,
    RoomResultEnvelope,
)
from .gatekeeper import GatekeeperReport, verify_room_loot
from .node_runner import (
    AdapterError,
    BwrapCommandSpec,
    LocalDevBackend,
    NodeDaemon,
    SubprocessBwrapBackend,
    build_bwrap_command,
    run_confined_room,
)
from .proxy import EphemeralCredentialProxy
from .state_machine import RoomEncounter
from .transport import (
    ControlPlaneHub,
    InMemoryTransport,
    NodeWorkerClient,
    ZmqTransportAvailable,
)

__all__ = [
    "AdapterError",
    "ArtifactBlob",
    "BwrapCommandSpec",
    "ControlPlaneHub",
    "EphemeralCredentialProxy",
    "GatekeeperReport",
    "InMemoryTransport",
    "LocalDevBackend",
    "NodeCapabilities",
    "NodeDaemon",
    "NodeWorkerClient",
    "RoomContract",
    "RoomDispatchEnvelope",
    "RoomEncounter",
    "RoomManifest",
    "RoomResultEnvelope",
    "SubprocessBwrapBackend",
    "ZmqTransportAvailable",
    "build_bwrap_command",
    "run_confined_room",
    "verify_room_loot",
]
