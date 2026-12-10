# Variants and card renderers

BallsDex draws the card shown by commands like `/balls info` and `/balls last` with a **renderer**: a function
that takes a `BallInstance` and returns an image. You can choose another renderer for a single
instance, a special or a whole ball, and your package can add its own renderers.

![From left to right: the default card, a full art variant, the "golden" renderer from this page, and the same renderer with the Shiny special](renderer-examples.webp)

From left to right: the default renderer, a **Full art** variant using the `fullart` renderer,
the [`golden` renderer written below](#writing-a-renderer), and `golden` again on an instance
with the Shiny special.

## Choosing a renderer

A renderer can be set in four places. The first one that is set wins:

1. The instance's **variant**
2. The instance's **special**
3. The **ball**
4. The default renderer

If the selected name isn't registered, for example because the package that provides it was
disabled, the default renderer is used instead.

BallsDex comes with these renderers:

| Name | Description |
|---|---|
| *(default)* | The usual card: regime or special background, artwork, ability, stats and credits. |
| `fullart` | The artwork fills the whole card, with the text drawn over it. |
| `blackscreen` | A blank image, only meant for testing. |

On the admin panel, the renderer is picked from a dropdown in the "Advanced" section of a ball
or a special, or directly on a variant.

## Variants

A variant is an alternative look for one ball, given to specific instances. Unlike a special, it
doesn't change the background or rarity, and it isn't rolled when catching: an admin sets it on
the instances that should have it.

A variant has:

- **Name**: only shown on the admin panel.
- **Base ball**: the ball this variant belongs to. It can only be given to instances of that
  ball.
- **Collection card**: replaces the ball's artwork on the card.
- **Credits**: added to the card as "Variant Author".
- **Renderer**: optional, takes priority over the special's and the ball's.

To give a variant to an instance:

1. On the admin panel, open **Variants** and create the variant, choosing its base ball.
2. Open the instance in **Ball instances** and select the variant in the **Variant** field.
   Saving is refused if the variant belongs to another ball.

The full art card at the top of this page is a variant with `fullart` as its renderer and the
same collection card as the ball.

## Writing a renderer

A renderer is any function with this signature:

```py
def my_renderer(ball_instance: BallInstance) -> tuple[Image.Image, dict[str, Any]]: ...
```

It returns a Pillow image and the keyword arguments given to `Image.save`, usually
`{"format": "WEBP"}`.

This example adds a `golden` renderer to a package, giving the card a gold tint and frame. It
assumes you already [created a package](custom-package.md#creating-your-package) named
`golden_cards`.

### 1. Drawing the card

Create `golden_cards/renderer.py`:

```py title="extra/golden_cards/golden_cards/renderer.py"
from typing import TYPE_CHECKING, Any

from PIL import Image, ImageDraw, ImageOps

from ballsdex.core.image_generator.renderer_default import (
    COLLECTION_CARD_CORNERS,
    artwork_size,
    open_image,
    put_card_info,
)

if TYPE_CHECKING:
    from bd_models.models import BallInstance

GOLD = (212, 175, 55, 255)


def draw_golden_card(ball_instance: "BallInstance") -> tuple[Image.Image, dict[str, Any]]:
    ball = ball_instance.countryball

    # start from the usual background: the special's if there is one, otherwise the regime's
    background = ball_instance.special_card or ball.cached_regime.background
    image = open_image(background)

    # give the whole background a gold tint
    image = Image.blend(image, Image.new("RGBA", image.size, GOLD), 0.35)

    # paste the artwork (the variant's card if it has one) and outline it in gold
    artwork = open_image(ball_instance.collection_card)
    image.paste(ImageOps.fit(artwork, artwork_size), COLLECTION_CARD_CORNERS[0])
    artwork.close()
    draw = ImageDraw.Draw(image)
    draw.rectangle(COLLECTION_CARD_CORNERS, outline=GOLD, width=12)
    draw.rectangle((0, 0, image.width - 1, image.height - 1), outline=GOLD, width=30)

    # name, ability, stats, economy icon and credits, the same as the default card
    return put_card_info(ball_instance, image, cache_key=f"golden-{background.name}")
```

A few things to know when writing your own:

- Use `ball_instance.collection_card` rather than `ball.collection_card`, so variants keep
  working with your renderer.
- Open images with `open_image`. It releases the file once loaded, which matters because balls,
  specials and variants stay cached for the bot's whole lifetime.
- `put_card_info` draws everything except the background and artwork. Its `cache_key` names the
  cached credits text colour, so give it a key that is unique to your background.
- **Keep the credits.** If you don't use `put_card_info`, your card must still show the
  "Created by El Laggron" line and the artwork credits, as the licence requires.

### 2. Registering it

Register the renderer under a name in your app's `ready()` method:

```py title="extra/golden_cards/golden_cards/apps.py" hl_lines="8-13"
from django.apps import AppConfig


class GoldenCardsConfig(AppConfig):
    name = "golden_cards"
    verbose_name = "Golden cards"

    def ready(self):
        from ballsdex.core.image_generator.image_gen import register_renderer

        from .renderer import draw_golden_card

        register_renderer("golden", draw_golden_card)
```

The bot and the admin panel are separate processes, and both call `ready()`. Registering there
makes the renderer usable by the bot and selectable in the admin panel. Import inside `ready()`
as shown, since models can't be imported before Django has loaded the apps.

The name is what gets saved in the database. `register_renderer` raises `ValueError` if the
name is empty or already taken, so prefix it with your package's name if it might clash.

!!! warning
    If your package is disabled, cards using your renderer fall back to the default one. The
    admin panel keeps the saved name and shows it as "golden (not loaded)" instead of discarding
    it, so the renderer comes back once the package is enabled again.

### 3. Testing it

Restart the admin panel, select `golden` as the renderer of a ball, then preview it:

```bash
docker compose run admin-panel django-admin preview --ball France > image.png
```

Add `--special Shiny` to see it with a special's background. Without Docker, run
`DJANGO_SETTINGS_MODULE=admin_panel.settings python3 -m django preview` instead.
