"""
HTMX-friendly views to load default Bot Rules offered by installed apps.

Any app can ship ready-made flows by listing JSON files in a ``bot_rule_files``
attribute on its AppConfig (the same idea as ``automation_files`` for
Automations), so this app never names a specific model. Each entry holds the
rule's fields plus its ``nodes`` and ``edges``; a node's ``config`` may carry
``"content_type": {"app_label": ..., "model": ...}``, which is resolved to the
local ``content_type_id`` when the rule is created.
"""

# Standard library imports
import json
import logging
from pathlib import Path

# Third-party imports (Django)
from django.contrib import messages
from django.db import transaction

# First party imports (Horilla)
from horilla.apps import apps
from horilla.auth.mixins import LoginRequiredMixin
from horilla.contrib.core.models import HorillaContentType
from horilla.contrib.utils.middlewares import get_active_company
from horilla.utils.decorators import (
    htmx_required,
    method_decorator,
    permission_required_or_denied,
)
from horilla.utils.translation import gettext_lazy as _
from horilla.views.generic import TemplateView, View
from horilla.web import ScriptResponse

# Local imports
from .models import (
    WhatsAppAccount,
    WhatsAppBotRule,
    WhatsAppBotRuleEdge,
    WhatsAppBotRuleNode,
)

logger = logging.getLogger(__name__)

RULE_MODEL = "whatsapp.whatsappbotrule"


def _iter_default_bot_rules():
    """Yield (app_config, source_file, entry) for every default bot rule on disk."""
    for app_config in apps.get_app_configs():
        for bot_rule_file in getattr(app_config, "bot_rule_files", []):
            json_path = Path(app_config.path) / bot_rule_file
            if not json_path.exists():
                continue
            try:
                with open(json_path, "r", encoding="utf-8") as handle:
                    data = json.load(handle)
            except (OSError, ValueError):
                logger.exception("Could not read default bot rules in %s", json_path)
                continue
            for entry in data:
                if entry.get("model") == RULE_MODEL:
                    yield app_config, bot_rule_file, entry


def _resolve_config(config):
    """
    Return a copy of a node config with ``content_type`` (app_label/model)
    swapped for ``content_type_id``; None if the model is not installed.
    """
    resolved = dict(config or {})
    content_type_info = resolved.pop("content_type", None)
    if content_type_info:
        content_type = HorillaContentType.objects.filter(
            app_label=content_type_info.get("app_label"),
            model=content_type_info.get("model"),
        ).first()
        if content_type is None:
            return None
        resolved["content_type_id"] = content_type.pk
    return resolved


@method_decorator(htmx_required, name="dispatch")
@method_decorator(
    permission_required_or_denied(["whatsapp.add_whatsappbotrule"]),
    name="dispatch",
)
class LoadBotRuleModalView(LoginRequiredMixin, TemplateView):
    """Modal: pick an account and the default bot rules to create for it."""

    template_name = "whatsapp_bot_rule/load_bot_rule.html"

    def get_context_data(self, **kwargs):
        """List default bot rules from installed apps and the company's accounts."""
        context = super().get_context_data(**kwargs)
        context["bot_rules"] = [
            {
                "name": entry["fields"].get("name", ""),
                "description": entry["fields"].get("description", ""),
                "module": app_config.verbose_name or app_config.label,
            }
            for app_config, _source, entry in _iter_default_bot_rules()
        ]
        accounts = WhatsAppAccount.objects.all()
        company = get_active_company(self.request)
        if company:
            accounts = accounts.filter(company=company)
        context["accounts"] = list(accounts)
        return context


@method_decorator(htmx_required, name="dispatch")
@method_decorator(
    permission_required_or_denied(["whatsapp.add_whatsappbotrule"]),
    name="dispatch",
)
class CreateSelectedBotRulesView(LoginRequiredMixin, View):
    """Create the selected default bot rules (with nodes and edges) for one account."""

    def post(self, request, *args, **kwargs):
        """Create each selected rule that doesn't already exist on the account."""
        selected_names = request.POST.getlist("selected_bot_rules")
        company = get_active_company(request)

        accounts = WhatsAppAccount.objects.all()
        if company:
            accounts = accounts.filter(company=company)
        try:
            account = accounts.filter(pk=request.POST.get("account") or 0).first()
        except (ValueError, OverflowError):
            account = None
        if account is None:
            messages.error(request, _("Please select a valid WhatsApp account."))
            # 200, because HTMX does not run the script of an error response
            return ScriptResponse(msgs=True, close=True)

        created, skipped = [], []
        for _app_config, _source, entry in _iter_default_bot_rules():
            fields = entry["fields"]
            name = fields.get("name", "")
            if name not in selected_names:
                continue
            if WhatsAppBotRule.objects.filter(account=account, name=name).exists():
                skipped.append(name)
                continue
            if self._create_rule(request, account, company, entry):
                created.append(name)

        if created and skipped:
            messages.success(
                request,
                _(
                    "%(created)s bot rule(s) loaded. %(skipped)s already exist and were skipped."
                )
                % {"created": len(created), "skipped": len(skipped)},
            )
        elif created:
            messages.success(request, _("Bot rules loaded successfully."))
        elif skipped:
            messages.warning(request, _("All selected bot rules already exist."))
        else:
            messages.info(request, _("No bot rules were processed."))

        if created and not account.bot_enabled:
            messages.warning(
                request,
                _(
                    "Turn on the bot for this account, or the loaded rules will not run."
                ),
            )

        return ScriptResponse(reload=True, close=True)

    @staticmethod
    def _create_rule(request, account, company, entry):
        """
        Create one rule with its nodes and edges, all or nothing. Returns False
        (and creates nothing) if a node's model isn't installed.
        """
        fields = entry["fields"]
        node_configs = {}
        for node in entry.get("nodes", []):
            config = _resolve_config(node.get("config"))
            if config is None:
                logger.warning(
                    "Bot rule %s not loaded: a node model is not installed.",
                    fields.get("name"),
                )
                return False
            node_configs[node["node_key"]] = config

        with transaction.atomic():
            rule = WhatsAppBotRule.objects.create(
                name=fields.get("name", ""),
                description=fields.get("description", ""),
                trigger_type=fields.get("trigger_type", "inbound_message"),
                trigger_keywords=fields.get("trigger_keywords") or None,
                retrigger_cooldown_value=fields.get("retrigger_cooldown_value", 5),
                retrigger_cooldown_unit=fields.get(
                    "retrigger_cooldown_unit", "minutes"
                ),
                is_active=fields.get("is_active", True),
                account=account,
                company=company or account.company,
                created_by=request.user,
                updated_by=request.user,
            )
            nodes = {}
            for node in entry.get("nodes", []):
                nodes[node["node_key"]] = WhatsAppBotRuleNode.objects.create(
                    flow=rule,
                    node_key=node["node_key"],
                    node_type=node["node_type"],
                    config=node_configs[node["node_key"]],
                    order=node.get("order", 0),
                    is_start=node.get("is_start", False),
                    company=rule.company,
                    created_by=request.user,
                    updated_by=request.user,
                )
            for edge in entry.get("edges", []):
                WhatsAppBotRuleEdge.objects.create(
                    flow=rule,
                    source_node=nodes[edge["source"]],
                    target_node=nodes[edge["target"]],
                    source_handle=edge.get("handle", ""),
                    company=rule.company,
                    created_by=request.user,
                    updated_by=request.user,
                )
        return True
