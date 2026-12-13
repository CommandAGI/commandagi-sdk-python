"""CommandAGI — the Python SDK.

Drive the whole platform as code: agent threads, memory, integrations — and live embodiments
(computers, robots, simulated worlds) you watch and control.

    from commandagi import CommandAGI

    cagi = CommandAGI()                                   # reads COMMANDAGI_API_KEY
    cagi.threads.create(intent="Summarise this week's robotics news")

    with cagi.launch("simulation/arm-cell") as world:     # a world YOU drive (no agent)
        world.sim.run()                                   # a launched simulation starts paused
        world.sim.ik(target=[0.08, -0.12, 0.86])          # the arm's tool point, in metres
        print(world.describe()["world"]["robots"])        # the world now

The typed surface is generated from the CommandAGI SDK schema (``commandagi-sdk.schema.json``),
identically for every language; ``call(tool, args)`` reaches any tool.
"""
from ._generated import (
    DEFAULT_BASE_URL,
    ENV_API_KEY,
    ENV_BASE_URL,
    ENV_THREAD_ID,
    SDK_SCHEMA,
    DesktopControls,
    RobotControls,
    SimControls,
)

# The client (and its HTTP and WebSocket dependencies) loads on first use, so `commandagi.design` — which
# declares structure and never touches the network — imports anywhere, Pyodide included.
_CLIENT_NAMES = ("CommandAGI", "CommandAGIError", "Session")
# Standalone local desktop-vm-runtime client (zero API key, requests only; loads on first use).
_LOCAL_COMPUTER_NAMES = (
    "LocalComputer",
    "LocalComputerError",
    "ENV_LOCAL_PORT",
    "ENV_LOCAL_URL",
    "DEFAULT_LOCAL_PORT",
)
# The 3D kernel's client (observe, export, measure) uses the standard library only; it loads on first use too.
_KERNEL_NAMES = ("Kernel", "KernelError")
# Business intelligence & command layer (standard library only; loads on first use).
_BUSINESS_NAMES = (
    "compute_unit_economics",
    "compute_channel_mix",
    "compute_market_share",
    "detect_trend_signals",
    "filter_datasets",
    "analyze_revenue_funnel",
    "evaluate_experiment",
    "create_business_command",
    "validate_business_command",
    "command_from_session_opportunity",
    "rollup_telemetry_to_business",
)


def __getattr__(name):
    if name in _CLIENT_NAMES:
        from . import client

        return getattr(client, name)
    if name in _LOCAL_COMPUTER_NAMES:
        from . import local_computer

        return getattr(local_computer, name)
    if name in _KERNEL_NAMES:
        from . import kernel

        return getattr(kernel, name)
    if name in _BUSINESS_NAMES:
        from . import business

        return getattr(business, name)
    raise AttributeError(f"module 'commandagi' has no attribute {name!r}")


__all__ = [
    "CommandAGI",
    "CommandAGIError",
    "Session",
    "LocalComputer",
    "LocalComputerError",
    "ENV_LOCAL_PORT",
    "Kernel",
    "KernelError",
    "DesktopControls",
    "RobotControls",
    "SimControls",
    "SDK_SCHEMA",
    "ENV_API_KEY",
    "ENV_BASE_URL",
    "ENV_THREAD_ID",
    "DEFAULT_BASE_URL",
]
__version__ = "0.6.9"
