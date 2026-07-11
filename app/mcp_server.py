import json
from pathlib import Path
from typing import Any

from fastmcp import FastMCP

from app.config import settings
from app.vision import detect_object
from app.vision_client import VisionAPIError, VisionClient

client = VisionClient()

mcp = FastMCP(
    name="Vision Detection",
    instructions=(
        "Local camera vision detection powered by Ollama. "
        "Start the vision server with ./run-server.sh before using live camera tools. "
        "Use analyze_image for one-off analysis of local image files."
    ),
)


@mcp.tool
async def get_detection_status() -> dict[str, Any]:
    """Get current vision detection status, scene objects, and configuration."""
    return await client.get_status()


@mcp.tool
async def observe_scene(
    target: str | None = None,
    include_objects: bool = True,
) -> dict[str, Any]:
    """Capture the current camera frame and analyze it with local vision AI."""
    return await client.observe(target=target, include_objects=include_objects)


@mcp.tool
async def list_detections(limit: int = 10) -> dict[str, Any]:
    """List recent positive detection events from the vision server."""
    return await client.list_detections(limit=limit)


@mcp.tool
async def get_latest_detection() -> dict[str, Any] | None:
    """Return the most recent positive detection event, if one exists."""
    return await client.get_latest_detection()


@mcp.tool
async def configure_detection(
    target: str | None = None,
    interval: float | None = None,
    cooldown: float | None = None,
    detecting: bool | None = None,
) -> dict[str, Any]:
    """Update live detection settings such as target object, scan interval, or cooldown."""
    return await client.update_config(
        target=target,
        interval=interval,
        cooldown=cooldown,
        detecting=detecting,
    )


@mcp.tool
async def analyze_image(
    image_path: str,
    target: str | None = None,
    include_objects: bool = True,
) -> dict[str, Any]:
    """Analyze a local image file for a target object using Ollama vision."""
    path = Path(image_path).expanduser().resolve()
    if not path.is_file():
        raise ValueError(f"Image not found: {path}")

    result = await detect_object(
        path,
        target=target or settings.target_object,
        include_objects=include_objects,
    )
    result["image_path"] = str(path)
    return result


@mcp.tool
async def vision_health() -> dict[str, Any]:
    """Check whether the vision server and Ollama backend are reachable."""
    try:
        health = await client.health()
        status = await client.get_status()
        return {
            "server": "ok",
            "api_url": client.base_url,
            "health": health,
            "detecting": status.get("detecting"),
            "target": status.get("target"),
        }
    except VisionAPIError as exc:
        return {
            "server": "unavailable",
            "api_url": client.base_url,
            "error": str(exc),
        }


@mcp.resource("vision://status")
async def vision_status_resource() -> str:
    """Current detection status as JSON."""
    status = await client.get_status()
    return json.dumps(status, indent=2)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
