from __future__ import annotations

from typing import TYPE_CHECKING

from .renderer_default import draw_card_blackscreen, draw_card_default, draw_card_fullart

if TYPE_CHECKING:
    from typing import Any, Callable

    from PIL import Image

    from bd_models.models import BallInstance

    Renderer = Callable[[BallInstance], tuple[Image.Image, dict[str, Any]]]

DEFAULT_RENDERER = draw_card_default
RENDERERS: dict[str, Renderer] = {
    "": draw_card_default,
    "blackscreen": draw_card_blackscreen,
    "fullart": draw_card_fullart,
}


def register_renderer(name: str, renderer: Renderer):
    """
    Register a card renderer that can then be selected on a ball, special or variant.

    Call this from your package's `AppConfig.ready()` so that the renderer is registered in both
    the bot and the admin panel, which run in separate processes.

    Parameters
    ----------
    name: str
        The name stored in the database and shown in the admin panel. Must be unique.
    renderer: Renderer
        A function taking a `BallInstance` and returning the image with its save options.

    Raises
    ------
    ValueError
        The name is empty or already registered.
    """
    if not name:
        raise ValueError("Renderer name cannot be empty.")
    if name in RENDERERS:
        raise ValueError(f'A renderer named "{name}" is already registered.')
    RENDERERS[name] = renderer


def get_renderer(ball_instance: BallInstance) -> Renderer:
    if ball_instance.cached_variant and ball_instance.cached_variant.renderer:
        return RENDERERS.get(ball_instance.cached_variant.renderer) or DEFAULT_RENDERER
    if ball_instance.specialcard and ball_instance.specialcard.renderer:
        return RENDERERS.get(ball_instance.specialcard.renderer) or DEFAULT_RENDERER
    if ball_instance.countryball.renderer:
        return RENDERERS.get(ball_instance.countryball.renderer) or DEFAULT_RENDERER

    return DEFAULT_RENDERER


def draw_card(ball_instance: BallInstance) -> tuple[Image.Image, dict[str, Any]]:
    return get_renderer(ball_instance)(ball_instance)
