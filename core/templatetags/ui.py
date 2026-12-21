from django import template
from django.utils.html import format_html_join

register = template.Library()


@register.filter
def tabs(spec):
    return [tuple(p.split(":", 1)) for p in spec.split(",")]


@register.filter
def changes(data):
    if not isinstance(data, dict) or not data:
        return ""
    if "new" in data or "old" in data:
        return "سجل جديد" if "new" in data else "حُذف"
    if data.get("failed"):
        return "محاولة فاشلة"
    items = [(k, v[0] if isinstance(v, list) else "", v[1] if isinstance(v, list) else v)
             for k, v in data.items()]
    return format_html_join("، ", "{}: {} ← {}", ((k, b, a) for k, b, a in items))


@register.filter
def make_list_csv(value):
    return [x.strip() for x in str(value).split(",")]
