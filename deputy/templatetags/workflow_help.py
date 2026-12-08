from django import template

from deputy.workflow_guides import GUIDES_BY_SLUG

register = template.Library()


@register.inclusion_tag("deputy/_workflow_inline_help.html")
def workflow_help(slug):
    return {"guide": GUIDES_BY_SLUG[slug]}
