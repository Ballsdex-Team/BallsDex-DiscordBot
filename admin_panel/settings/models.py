from __future__ import annotations

import random
import re
import warnings
from string import Formatter
from typing import TYPE_CHECKING, cast

import regex
from discord.utils import escape_markdown, escape_mentions
from django.conf import settings as django_settings
from django.core.validators import MaxValueValidator, RegexValidator
from django.db import models
from django.db.models import F, Q
from django.db.models.signals import post_init
from django.dispatch import receiver
from django.forms import ValidationError
from django.utils import timezone
from django.utils.functional import cached_property

if TYPE_CHECKING:
    import discord

    from ballsdex.core.bot import BallsDexBot
    from bd_models.models import Ball, BallInstance

COLON_IDS_RE = re.compile(r"^(\d{17,21}(;\d{17,21})*)?$")
SLASH_COMMAND_RE = regex.compile(
    r"^[-_\u02BC\p{L}\p{N}\p{sc=Deva}\p{sc=Thai}]{1,32}$", regex.UNICODE
)  # standard re doesnt support unicode charsets


def validate_slash_command(value: str):
    if not SLASH_COMMAND_RE.fullmatch(value):
        raise ValidationError("Invalid slash command name", code="invalid")
    if not value.lower() == value:
        raise ValidationError("Slash command must be lowercase", code="invalid")


def validate_placeholders(text: str, allowed: set[str]):
    """
    Ensure a text only contains known `{placeholders}`, and can be safely formatted.

    Parameters
    ----------
    text: str
        The text to validate.
    allowed: set[str]
        The names of the placeholders that can be used.

    Raises
    ------
    ValidationError
        A placeholder is unknown or malformed.
    """
    available = ", ".join(f"{{{x}}}" for x in sorted(allowed))
    try:
        fields = list(Formatter().parse(text))
    except ValueError:
        raise ValidationError(
            f"Malformed braces. Available placeholders: {available}. Use {{{{ and }}}} to display braces.",
            code="invalid",
        )
    for _, name, spec, conversion in fields:
        if name is None:
            continue
        if name not in allowed or spec or conversion:
            field = name + (f"!{conversion}" if conversion else "") + (f":{spec}" if spec else "")
            raise ValidationError(
                f"Unknown placeholder {{{field}}}. Available placeholders: {available}.", code="invalid"
            )


DISCORD_INVITE_RE = re.compile(r"^https?://(discord.gg|discord(app)?.com/invite)/[a-zA-Z0-9]+$")
DISCORD_WEBHOOK_RE = re.compile(r"^https://discord.com/api/webhooks/[0-9]{17,22}/[a-zA-Z0-9-_]{68}$")
SENTRY_ENV_RE = re.compile(r"^(?!None$)[^\s/]{,64}$")
PYTHON_PATH_RE = re.compile(r"^[a-zA-Z_][\\.a-zA-Z0-9_]+$")


class Settings(models.Model):
    # base settings
    bot_token = models.CharField(help_text="Discord bot token", max_length=80, default="")
    prefix = models.CharField(help_text="Prefix for all text commands", max_length=10, default="b.")
    collectible_name = models.TextField(
        help_text="The singular name of your collectible", default="countryball", validators=(validate_slash_command,)
    )
    plural_collectible_name = models.TextField(
        help_text="The plural name of your collectible", default="countryballs", validators=(validate_slash_command,)
    )

    bot_name = models.TextField(help_text="The name of your bot", default="BallsDex")
    balls_slash_name = models.TextField(
        help_text='Overrides "/balls" slash command', default="balls", validators=(validate_slash_command,)
    )
    site_base_url = models.URLField(
        default="http://localhost:8000", help_text="Base URL of this website, accessible with admin commands."
    )

    # currency stuff
    currency_name = models.CharField(
        max_length=32,
        null=True,
        blank=True,
        default=None,
        help_text="Name of your currency. Warning: currency is disabled until you set this value. "
        "The core bot does not yet come with user-facing commands to manage currency.",
        validators=(validate_slash_command,),
    )
    currency_plural_name = models.CharField(
        max_length=32, null=True, blank=True, default=None, help_text="Plural name of your currency."
    )
    currency_symbol = models.CharField(
        max_length=4, null=True, blank=True, default=None, help_text="A symbol for your currency."
    )
    currency_symbol_before = models.BooleanField(
        default=False, help_text="If enabled, your currency symbol will be placed before the amount."
    )
    currency_emoji_id = models.BigIntegerField(
        null=True,
        blank=True,
        default=None,
        help_text="Optional emoji ID for your currency. When set, the emoji is shown instead of the currency "
        "name. The bot must have access to this emoji.",
    )

    @cached_property
    def currency_plural(self) -> str:
        if not self.currency_name:
            return "currencies"
        return self.currency_plural_name or self.currency_name + "s"

    @cached_property
    def currency_enabled(self) -> bool:
        return bool(self.currency_name)

    def currency_emoji(self, bot: "BallsDexBot") -> str | None:
        if not self.currency_emoji_id:
            return None
        emoji = bot.get_emoji(self.currency_emoji_id)
        return str(emoji) if emoji else None

    def currency_display_name(self, bot: "BallsDexBot | None" = None) -> str:
        emoji = self.currency_emoji(bot) if bot is not None else None
        return emoji or self.currency_name or ""

    def currency_display_plural(self, bot: "BallsDexBot | None" = None) -> str:
        emoji = self.currency_emoji(bot) if bot is not None else None
        return emoji or self.currency_plural

    # further customization
    favorited_collectible_emoji = models.CharField(
        help_text="Emoji for the favorited collectibles",
        default="\N{HEAVY BLACK HEART}\N{VARIATION SELECTOR-16}",
        max_length=3,
    )
    max_favorites = models.PositiveIntegerField(help_text="Maximum number of favorites configurable", default=20)
    max_attack_bonus = models.PositiveIntegerField(
        help_text="Min/max bonus for attack statistic. A value of 20 means it goes from -20% to 20%", default=20
    )
    max_health_bonus = models.PositiveIntegerField(
        help_text="Min/max bonus for health statistic. A value of 20 means it goes from -20% to 20%", default=20
    )
    show_rarity = models.BooleanField(
        help_text="Whether to show the rarity on the card (replaces economy icon)", default=False
    )
    catch_button_label = models.CharField(max_length=80, help_text="Label of the catch button", default="Catch me")

    class TipPosition(models.IntegerChoices):
        ABOVE_BUTTON = 1, "Above the catch button"
        BELOW_BUTTON = 2, "Below the catch button"

    tip_chance = models.PositiveIntegerField(
        help_text="Percentage of spawns displaying a random tip below the message. A value of 10 means 10% of "
        "spawns. Set to 0 to disable tips on spawns. Server admins can also opt out individually.",
        default=0,
        validators=(MaxValueValidator(100),),
    )
    command_tip_chance = models.PositiveIntegerField(
        help_text="Percentage of collection commands (list, completion, duplicate and compare) displaying a random "
        "tip below their output. Set to 0 to disable tips on commands. Server admins can also opt out individually.",
        default=0,
        validators=(MaxValueValidator(100),),
    )
    tip_position = models.PositiveSmallIntegerField(
        help_text="Where the tip is placed within the spawn message.",
        choices=TipPosition,
        default=TipPosition.ABOVE_BUTTON,
    )
    tip_container = models.BooleanField(
        help_text="Whether to wrap the tip in a container, giving it a visible box instead of plain text.",
        default=False,
    )

    # spawn algorithm details
    spawn_chance_min = models.PositiveIntegerField(
        help_text="Minimum base chance value to spawn a ball. Lower value leads to more spawn.", default=40
    )
    spawn_chance_max = models.PositiveIntegerField(
        help_text="Maximum base chance value to spawn a ball. Lower value leads to more spawn. "
        "A wide range between min and max leads to a broader difference in spawn times.",
        default=55,
    )
    spawn_manager = models.TextField(
        help_text="Python path to a class that will handle spawn logic.",
        default="ballsdex.packages.countryballs.spawn.SpawnManager",
        validators=(RegexValidator(PYTHON_PATH_RE, message="This is not a valid Python path."),),
    )

    # /about command
    about_description = models.TextField(
        help_text="A small text bot shown in the /about command.",
        default="Collect countryballs on Discord, exchange them and battle with friends!",
    )
    repository = models.URLField(
        help_text="URL to the repository with the source code.",
        default="https://github.com/Ballsdex-Team/BallsDex-DiscordBot",
    )
    discord_invite = models.URLField(
        help_text="Invite to a Discord server that you own. Shown in /about and to blacklisted users.",
        default="",
        validators=(RegexValidator(DISCORD_INVITE_RE, message="This is not a valid Discord invite."),),
    )
    terms_of_service = models.URLField(help_text="Link to your terms of service.", default="")
    privacy_policy = models.URLField(help_text="Link to your privacy policy.", default="")

    # admin command control
    admin_channel_ids = models.TextField(
        help_text="Semicolon-delimited channel IDs where staff may bypass inventory privacy. Ignored for owners."
        "If empty, then admin commands can be used everywhere.",
        validators=(RegexValidator(COLON_IDS_RE, message="The IDs must be semicolon-separated"),),
        blank=True,
        default="",
    )

    @cached_property
    def inv_privacy_bypass_ids(self) -> list[int]:
        return [] if self.admin_channel_ids is None else [int(x) for x in self.admin_channel_ids.split(";") if x]

    webhook_logging = models.URLField(
        help_text="An optional Discord Webhook where admin events will be logged.",
        validators=(RegexValidator(DISCORD_WEBHOOK_RE, message="Only Discord webhooks are supported."),),
        null=True,
        blank=True,
        default=None,
    )

    # ownership
    team_owners = models.BooleanField(
        help_text="Whether to consider Discord Developer Team members (regardless of their roles) as owner of the bot.",
        default=False,
    )
    coowners = models.TextField(
        help_text="A list of user IDs that must be considered bot owners. This will give them full privilege.",
        validators=(RegexValidator(COLON_IDS_RE, message="The IDs must be semicolon-separated"),),
        null=True,
        blank=True,
        default=None,
    )

    @cached_property
    def co_owners(self):
        return [] if self.coowners is None else [int(x) for x in self.coowners.split(";") if x]

    prometheus_enabled = models.BooleanField(help_text="Enable the Prometheus metrics collection", default=False)
    prometheus_host = models.GenericIPAddressField(help_text="IP to bind for Prometheus server", default="0.0.0.0")
    prometheus_port = models.PositiveIntegerField(help_text="Port to bind for Prometheus server", default=15260)

    # discord OAuth2 details
    client_id = models.PositiveBigIntegerField(
        help_text="OAuth2 Discord application ID", null=True, blank=True, default=None
    )
    client_secret = models.TextField(help_text="OAuth2 Discord application secret", null=True, blank=True, default=None)

    sentry_dsn = models.URLField(help_text="Sentry DSN URL for error reporting", null=True, blank=True, default=None)
    sentry_env = models.CharField(
        max_length=64,
        help_text="Sentry environment key",
        default="production",
        validators=(
            RegexValidator(
                SENTRY_ENV_RE,
                message="Sentry environment key cannot contain spaces, newlines or forward slashes, "
                'can\'t be the string "None", or exceed 64 characters.',
            ),
        ),
    )

    prompts: models.QuerySet[PromptMessage]
    tips: models.QuerySet[Tip]

    def _pick_prompt(
        self, category: PromptMessage.PromptType, model: Ball | None, instance: BallInstance | None
    ) -> PromptMessage | None:
        group_ids = {group.pk for group in model.cached_groups} if model else set()
        special_id = instance.special_id if instance else None
        prompts = [
            x
            for x in self.prompts.all()
            if x.category == category
            and x.is_active
            and (x.group_id is None or x.group_id in group_ids)
            and (x.special_id is None or x.special_id == special_id)
        ]
        if not prompts:
            return None
        return random.choices(population=prompts, weights=[x.rarity for x in prompts], k=1)[0]

    def get_random_message(
        self, category: PromptMessage.PromptType, model: Ball | None = None, instance: BallInstance | None = None
    ) -> str:
        """
        Pick a random message of the given category, weighted by rarity.

        Parameters
        ----------
        category: PromptMessage.PromptType
            The category of the message to pick.
        model: Ball | None
            The collectible the message is about. Messages restricted to a group are only picked if
            the collectible belongs to that group. If omitted, these messages are never picked.
        instance: BallInstance | None
            The caught collectible, if any. Messages restricted to a special event are only picked if
            the instance has it. If omitted, these messages are never picked.

        Returns
        -------
        str
            The raw message. If there is no message available, a default one is returned.
        """
        prompt = self._pick_prompt(category, model, instance)
        return prompt.message if prompt else DEFAULT_MESSAGES[category]

    def get_formatted_message(
        self,
        category: PromptMessage.PromptType,
        model: Ball,
        mention: str,
        bot: BallsDexBot,
        *,
        instance: BallInstance | None = None,
        guild: discord.Guild | None = None,
        **kwargs: str,
    ) -> str:
        """
        Pick a random message and substitute its placeholders.

        Parameters
        ----------
        category: PromptMessage.PromptType
            The category of the message to pick.
        model: Ball
            The collectible the message is about.
        mention: str
            The mention of the user, replacing `{user}`.
        bot: BallsDexBot
            The bot, used to resolve emojis.
        instance: BallInstance | None
            The caught collectible, if any.
        guild: discord.Guild | None
            The server where the message is sent, replacing `{server}`.
        **kwargs: str
            Additional placeholders.

        Returns
        -------
        str
            The formatted message, or the raw message if its placeholders are invalid.
        """
        from bd_models.models import groups

        prompt = self._pick_prompt(category, model, instance)
        message = prompt.message if prompt else DEFAULT_MESSAGES[category]
        if "{group}" in message:
            if prompt and prompt.group_id:
                # a restricted message must display its own group, not the one with the highest priority
                kwargs["group"] = groups[prompt.group_id].name
            else:
                kwargs["group"] = next((x.name for x in model.cached_groups), "")
        if "{regime}" in message:
            kwargs["regime"] = model.cached_regime.name
        try:
            return message.format(
                user=mention,
                ball=model.country,
                emoji=str(bot.get_emoji(model.emoji_id)),
                collectible=self.collectible_name,
                collectibles=self.plural_collectible_name,
                # server names are chosen by users, and not all prompts are sent with restricted mentions
                server=escape_markdown(escape_mentions(guild.name)) if guild else "this server",
                **{k: str(v) for k, v in kwargs.items()},
            )
        except ValueError, IndexError, KeyError, AttributeError:
            return message

    # not cached, as the active tips change over time with their date ranges
    @property
    def tip_messages(self) -> dict[str, float]:
        return {x.message: x.rarity for x in self.tips.all() if x.is_active}

    def get_random_tip(self) -> str | None:
        """
        Pick a random tip, weighted by rarity. Returns `None` if no tip is currently active.
        """
        tips = self.tip_messages
        if not tips:
            return None
        return random.choices(population=list(tips.keys()), weights=list(tips.values()), k=1)[0]

    def get_formatted_tip(self) -> str | None:
        """
        Pick a random tip and substitute its placeholders. Returns `None` if no tip is currently active.

        Slash command references (`</command name>`) are *not* resolved here, since this requires
        the bot to be running. Use `ballsdex.core.utils.formatting.format_command_mentions` for this.
        """
        tip = self.get_random_tip()
        if tip is None:
            return None
        try:
            return tip.format(
                collectible=self.collectible_name, collectibles=self.plural_collectible_name, bot=self.bot_name
            )
        except ValueError, IndexError, KeyError, AttributeError:
            return tip

    @property
    @warnings.deprecated("This setting returns nothing, Webhook notifications must be used instead")
    def log_channel(self):
        return None

    def clean(self) -> None:
        if Settings.objects.exclude(pk=self.pk).exists():
            raise ValidationError("You can only have one instance of settings.")

    def __str__(self) -> str:
        return "Global bot settings"

    class Meta:
        constraints = (
            models.CheckConstraint(
                condition=Q(Q(client_id=None) | Q(client_id=0), Q(client_secret=None) | Q(client_secret=""))
                | Q(client_id__isnull=False, client_secret__isnull=False),
                name="oauth_params_null_together",
                violation_error_message="client_id and client_secret must both be set or null, "
                "you cannot set only one.",
            ),
            models.CheckConstraint(
                condition=Q(spawn_chance_min__lte=F("spawn_chance_max")),
                name="spawn_chance_min_lt_max",
                violation_error_message="Minimum spawn chance value must be lower or equal to maximum chance.",
            ),
        )
        verbose_name_plural = "Settings"


class PromptMessage(models.Model):
    class PromptType(models.IntegerChoices):
        CATCH = 1
        WRONG = 2
        SPAWN = 3
        SLOW = 4

    settings = models.ForeignKey(Settings, on_delete=models.CASCADE, related_name="prompts")
    message = models.TextField(help_text="The message to send")
    category = models.PositiveSmallIntegerField(help_text="Message category", choices=PromptType)
    rarity = models.FloatField(default=1.0, help_text="Weight of message.")
    group = models.ForeignKey(
        "bd_models.BallGroup",
        # not SET_NULL, otherwise the message would become available to every collectible
        on_delete=models.CASCADE,
        related_name="prompts",
        blank=True,
        null=True,
        help_text="If set, this message is only picked for collectibles belonging to this group. "
        "Deleting the group also deletes the message.",
    )
    group_id: int | None
    special = models.ForeignKey(
        "bd_models.Special",
        # same as above
        on_delete=models.CASCADE,
        related_name="prompts",
        blank=True,
        null=True,
        help_text="If set, this message is only picked when the caught collectible has this special event. "
        "Only available for catch messages. Deleting the special event also deletes the message.",
    )
    special_id: int | None
    start_date = models.DateTimeField(
        blank=True, null=True, help_text="When the message starts being used. If blank, starts immediately"
    )
    end_date = models.DateTimeField(
        blank=True, null=True, help_text="When the message stops being used. If blank, the message never expires"
    )

    class Meta:
        constraints = (
            models.UniqueConstraint(
                fields=("message", "category", "group", "special"),
                name="message_category_group_special_unique_together",
                nulls_distinct=False,
            ),
            models.CheckConstraint(
                # 1 is PromptType.CATCH, the special event is only known once caught
                condition=Q(special__isnull=True) | Q(category=1),
                name="prompt_special_only_catch",
                violation_error_message="Only catch messages can be restricted to a special event.",
            ),
            models.CheckConstraint(
                condition=Q(start_date__isnull=True) | Q(end_date__isnull=True) | Q(start_date__lte=F("end_date")),
                name="prompt_start_date_lte_end_date",
                violation_error_message="The start date must be before the end date.",
            ),
        )

    @property
    def is_active(self) -> bool:
        """
        Whether the current time is within the date range of this message.
        """
        now = timezone.now()
        return (self.start_date is None or self.start_date <= now) and (self.end_date is None or now <= self.end_date)

    def clean(self) -> None:
        allowed = {"ball", "emoji", "collectible", "collectibles", "group", "regime", "server"}
        # nobody is involved yet when spawning
        if self.category != self.PromptType.SPAWN:
            allowed.add("user")
        if self.category == self.PromptType.WRONG:
            allowed.add("wrong")
        try:
            validate_placeholders(self.message, allowed)
        except ValidationError as e:
            raise ValidationError({"message": e})

    def validate_constraints(self, exclude: set[str] | None = None) -> None:
        # these fields aren't editable from the admin list, but constraints using them must still be checked there
        super().validate_constraints(exclude=set(exclude or ()) - {"group", "special"})

    def __str__(self) -> str:
        return self.message


# used when a category has no message available for a collectible
DEFAULT_MESSAGES: dict[int, str] = {
    PromptMessage.PromptType.CATCH: "{user} You caught **{ball}**!",
    PromptMessage.PromptType.WRONG: "{user} Wrong name!",
    PromptMessage.PromptType.SPAWN: "A wild {collectible} appeared!",
    PromptMessage.PromptType.SLOW: "{user} Sorry, this {collectible} was caught already!",
}


class Tip(models.Model):
    settings = models.ForeignKey(Settings, on_delete=models.CASCADE, related_name="tips")
    message = models.TextField(help_text="The tip to display below spawn messages")
    enabled = models.BooleanField(default=True, help_text="Disabled tips are never picked.")
    rarity = models.FloatField(default=1.0, help_text="Weight of tip.")
    start_date = models.DateTimeField(
        blank=True, null=True, help_text="When the tip starts being displayed. If blank, starts immediately"
    )
    end_date = models.DateTimeField(
        blank=True, null=True, help_text="When the tip stops being displayed. If blank, the tip never expires"
    )

    class Meta:
        constraints = (
            models.UniqueConstraint(fields=("message",), name="tip_message_unique"),
            models.CheckConstraint(
                condition=Q(start_date__isnull=True) | Q(end_date__isnull=True) | Q(start_date__lte=F("end_date")),
                name="tip_start_date_lte_end_date",
                violation_error_message="The start date must be before the end date.",
            ),
        )

    @property
    def is_active(self) -> bool:
        """
        Whether the tip is enabled and the current time is within its date range.
        """
        now = timezone.now()
        return (
            self.enabled
            and (self.start_date is None or self.start_date <= now)
            and (self.end_date is None or now <= self.end_date)
        )

    def clean(self) -> None:
        try:
            validate_placeholders(self.message, {"collectible", "collectibles", "bot"})
        except ValidationError as e:
            raise ValidationError({"message": e})

    def __str__(self) -> str:
        return self.message


@receiver(post_init, sender=Settings)
def load_details(sender: type[Settings], instance: Settings, **kwargs):
    from bd_models.apps import BdModelsConfig
    from bd_models.models import Ball, BallInstance

    django_settings.SOCIAL_AUTH_DISCORD_KEY = instance.client_id
    django_settings.SOCIAL_AUTH_DISCORD_SECRET = instance.client_secret

    BdModelsConfig.verbose_name = f"{instance.bot_name} models"
    Ball._meta.verbose_name = instance.collectible_name
    Ball._meta.verbose_name_plural = instance.plural_collectible_name
    BallInstance._meta.verbose_name = f"{instance.collectible_name} instance"
    BallInstance._meta.verbose_name_plural = f"{instance.collectible_name} instances"


class SettingsProxy:
    instance: Settings | None = None

    def __getattr__(self, name: str):
        if self.instance is None:
            raise RuntimeError("Settings aren't loaded yet")
        return getattr(self.instance, name)

    def __setattr__(self, name: str, value):
        if name == "instance":
            super().__setattr__(name, value)
        else:
            setattr(self.instance, name, value)


if TYPE_CHECKING:
    settings: Settings
else:
    settings = SettingsProxy()


def load_settings():
    instance = Settings.objects.prefetch_related("prompts", "tips").first()
    if not instance:
        raise RuntimeError("No Settings instance found!")
    singleton = cast(SettingsProxy, settings)
    singleton.instance = instance
