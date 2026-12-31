from typing import TYPE_CHECKING

import yaml
from django import forms
from django.contrib import admin, messages
from django.db import models
from django.forms import widgets
from django.utils.formats import date_format
from django.utils.timezone import localtime
from django_admin_action_forms import AdminActionForm, action_with_form

from .models import PromptMessage, Settings, Tip
from .services.yml_import import import_settings_from_yaml

if TYPE_CHECKING:
    from django.core.files.uploadedfile import UploadedFile
    from django.db.models import QuerySet
    from django.http import HttpRequest


class YAMLImportForm(AdminActionForm):
    file = forms.FileField(widget=forms.ClearableFileInput(attrs={"accept": ".yml,.yaml"}), allow_empty_file=False)


@admin.register(PromptMessage)
class PromptMessageAdmin(admin.ModelAdmin):
    search_help_text = """{user} will mention the user, not available for spawn messages.
{collectible} is the collectible name.
{collectibles} is the plural collectible name.
{ball} is the spawned collectible's name
{emoji} is the collectible's emoji.
{wrong} is what the user put for a wrong message.
{group} is the collectible's group. Messages using it are skipped for collectibles without a group.
{regime} is the collectible's regime.
{server} is the server's name.
Set a group to only use a message for the collectibles of that group.
Click on the dates of a message to change its date range or restrict it to a special event."""

    formfield_overrides = {models.TextField: {"widget": widgets.Textarea({"rows": 2, "cols": 60})}}

    list_display = ("category", "message", "rarity", "group", "special", "dates")
    list_editable = ("category", "message", "rarity", "group")

    list_filter = ("category", "group", "special")
    list_select_related = ("special",)
    autocomplete_fields = ("group", "special")
    exclude = ("settings", "id")

    # editable fields cannot be links
    list_display_links = ("dates",)

    search_fields = ("message",)

    list_per_page = 100

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        field = super().formfield_for_foreignkey(db_field, request, **kwargs)
        if field and db_field.name == "group":
            # the default width makes the list overflow
            field.widget.attrs["style"] = "width: 12em"
        return field

    @admin.display(description="Dates", ordering="start_date")
    def dates(self, obj: PromptMessage) -> str:
        start = date_format(localtime(obj.start_date), "Y-m-d") if obj.start_date else None
        end = date_format(localtime(obj.end_date), "Y-m-d") if obj.end_date else None
        if start and end:
            return f"{start} to {end}"
        if start:
            return f"From {start}"
        if end:
            return f"Until {end}"
        return "Always"

    def save_model(self, request, obj, form, change):
        if obj.settings_id is None:
            obj.settings = Settings.objects.first()
        super().save_model(request, obj, form, change)


@admin.register(Tip)
class TipAdmin(admin.ModelAdmin):
    search_help_text = """Tips are displayed in a box below spawn messages, one picked at random.
{collectible} is the collectible name.
{collectibles} is the plural collectible name.
{bot} is the bot's name.
</command name> mentions a slash command, e.g. </balls list> or </about>"""

    formfield_overrides = {models.TextField: {"widget": widgets.Textarea({"rows": 2, "cols": 60})}}

    list_display = ("message", "enabled", "rarity")
    list_editable = ("message", "enabled", "rarity")

    list_filter = ("enabled",)
    exclude = ("settings", "id")

    # otherwise, message is link
    list_display_links = None

    search_fields = ("message",)

    list_per_page = 100

    def save_model(self, request, obj, form, change):
        if obj.settings_id is None:
            obj.settings = Settings.objects.first()
        super().save_model(request, obj, form, change)


@admin.register(Settings)
class SettingsAdmin(admin.ModelAdmin):
    save_on_top = True
    formfield_overrides = {models.TextField: {"widget": widgets.TextInput}}
    fieldsets = [
        (None, {"fields": ("bot_token", "prefix")}),
        (
            "Bot personalization",
            {
                "description": "Important fields you should customize to make this bot your own",
                "fields": (
                    "collectible_name",
                    "plural_collectible_name",
                    "bot_name",
                    "balls_slash_name",
                    "site_base_url",
                ),
            },
        ),
        (
            "Currency support",
            {
                "description": "The bot provides a basic currency feature but is disabled by default, "
                "unless you configure the values below. It is recommended that you keep it disabled unless you have "
                "3rd-party integrations that will make use of the currency.\n"
                "Only admin commands and trade support are included in the core bot for now.",
                "fields": (
                    "currency_name",
                    "currency_plural_name",
                    "currency_symbol",
                    "currency_symbol_before",
                    "currency_emoji_id",
                ),
                "classes": ("collapse",),
            },
        ),
        (
            "Advanced personalization",
            {
                "description": "Advanced options to further personalize your bot",
                "fields": (
                    "catch_button_label",
                    "favorited_collectible_emoji",
                    "max_favorites",
                    "max_attack_bonus",
                    "max_health_bonus",
                    "spawn_chance_min",
                    "spawn_chance_max",
                    "show_rarity",
                    "tip_chance",
                    "tip_position",
                    "tip_container",
                    "spawn_manager",
                ),
                "classes": ("collapse",),
            },
        ),
        (
            "/about",
            {
                "description": "These fields will personalize the /about command",
                "fields": ("about_description", "discord_invite", "terms_of_service", "privacy_policy", "repository"),
            },
        ),
        (
            "Ownership and administration",
            {
                "description": "Configure how administrative actions must be handled.",
                "fields": ("admin_channel_ids", "webhook_logging", "team_owners", "coowners"),
            },
        ),
        (
            "Login with Discord",
            {
                "description": "Configure this to login to this panel using Discord OAuth2",
                "fields": ("client_id", "client_secret"),
            },
        ),
        (
            "Advanced",
            {
                "description": "Advanced settings, only use if you know what those settings mean",
                "classes": ("collapse",),
                "fields": ("sentry_dsn", "sentry_env"),
            },
        ),
    ]
    actions = ("import_yaml",)

    # disallow creating more than one instance
    def has_add_permission(self, request: "HttpRequest") -> bool:
        return super().has_add_permission(request) and Settings.objects.first() is None

    # and disallow deleting the singleton
    def has_delete_permission(self, request: "HttpRequest", obj: Settings | None = None) -> bool:
        return False

    @action_with_form(YAMLImportForm, description="Import YAML settings")
    def import_yaml(self, request: "HttpRequest", queryset: "QuerySet[Settings]", data: dict):
        if queryset.count() != 1:
            self.message_user(request, "You cannot select multiple entries", messages.ERROR)
            return
        s = queryset.get()

        file: "UploadedFile" = data["file"]
        content: dict = yaml.load(file, yaml.Loader)
        import_settings_from_yaml(content, s)

        self.message_user(request, "Settings imported!", messages.SUCCESS)
