from collections import defaultdict

from bd_models.models import (
    Ball,
    BallGroup,
    Economy,
    Regime,
    Special,
    Variant,
    balls,
    economies,
    groups,
    regimes,
    specials,
    variants,
)


async def refresh_cache():
    """
    Similar to the bot's `load_cache` function without the fancy display. Also handles
    initializing the connection to Tortoise.

    This must be called on every request, since the image generation relies on cache and we
    do *not* want caching in the admin panel to happen (since we're actively editing stuff).
    """
    balls.clear()
    async for ball in Ball.objects.all():
        balls[ball.pk] = ball

    regimes.clear()
    async for regime in Regime.objects.all():
        regimes[regime.pk] = regime

    economies.clear()
    async for economy in Economy.objects.all():
        economies[economy.pk] = economy

    specials.clear()
    async for special in Special.objects.all():
        specials[special.pk] = special

    group_ball_ids: dict[int, set[int]] = defaultdict(set)
    async for group_id, ball_id in BallGroup.objects.values_list("id", "countryballs__id"):
        if ball_id is not None:
            group_ball_ids[group_id].add(ball_id)

    groups.clear()
    async for group in BallGroup.objects.all():
        group._ball_ids = frozenset(group_ball_ids[group.pk])
        groups[group.pk] = group

    variants.clear()
    async for variant in Variant.objects.all():
        variants[variant.pk] = variant
