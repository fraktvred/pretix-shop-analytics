from decimal import Decimal
from urllib.parse import urlparse

from django.dispatch import receiver
from django.templatetags.static import static
from django.urls import reverse
from django.utils.html import escape, json_script
from django.utils.safestring import mark_safe
from django.utils.translation import gettext_lazy as _

from pretix.base.middleware import add_to_response_csp_via_request
from pretix.base.signals import order_canceled, order_paid
from pretix.control.signals import nav_organizer
from pretix.multidomain.urlreverse import eventreverse_absolute
from pretix.presale.signals import global_html_head, order_info_top

from .tasks import send_analytics_event
from .utils import short_hash


def _settings(organizer):
    s = organizer.settings
    if not s.get('shop_analytics_enabled'):
        return None
    return s


def _analytics_origin(script_url: str) -> str:
    parsed = urlparse(script_url)
    return f'{parsed.scheme}://{parsed.netloc}'


# --- Browser injection -------------------------------------------------------

@receiver(global_html_head, dispatch_uid='pretix_shop_analytics_head')
def inject_head(sender, request=None, **kwargs):
    if not request or not hasattr(request, 'organizer'):
        return ''
    s = _settings(request.organizer)
    if not s:
        return ''
    script_url = s.get('shop_analytics_script_url') or ''
    site_id = s.get('shop_analytics_site_id') or ''
    if not script_url or not site_id:
        return ''
    # Whitelist the analytics origin here rather than from `process_response`:
    # that signal is an EventPluginSignal and never fires on organizer-level
    # pages (shop index, customer account), which would leave the scripts below
    # injected but CSP-blocked. `connect-src` covers umami's POST to
    # {origin}/api/send.
    origin = _analytics_origin(script_url)
    add_to_response_csp_via_request(request, {
        'script-src': [origin],
        'connect-src': [origin],
    })
    # On custom (organizer/event) domains pretix swaps in a urlconf that does not
    # contain plugin `urlpatterns`, so reverse against the main domain and emit
    # an absolute URL. SITE_URL is already allowed in pretix's script-src CSP.
    dispatcher_url = eventreverse_absolute(
        False,
        'plugins:pretix_shop_analytics:dispatcher',
        kwargs={'organizer': request.organizer.slug},
    )
    # Plain staticfiles: pretix content-hashes the filename when collecting
    # static, so an upgrade busts the browser cache on its own.
    bootstrap_url = static('pretix_shop_analytics/bootstrap.js')
    body = s.get('shop_analytics_dispatcher_body') or ''
    performance_attr = ' data-performance="true"' if s.get('shop_analytics_performance_enabled') else ''
    # Order matters, and the three tags are not loaded the same way:
    #   * bootstrap.js and the umami script are both `defer` (never `async`), so
    #     they execute in document order — bootstrap first, which is what gets
    #     `window.pretixShopAnalyticsBeforeSend` (referenced via
    #     data-before-send) defined before umami's autotracked first pageview.
    #   * dispatcher.js is deliberately *not* deferred: it must define
    #     `window.shopAnalytics.track` before the deferred scripts run, since a
    #     parser-blocking script executes ahead of every deferred one.
    # Because umami executes after bootstrap.js, bootstrap.js waits for
    # `window.umami` before emitting its own init-time events.
    # data-exclude-hash: pretix jumps to in-page anchors (e.g. `#invoice-details`
    # during checkout); without it umami records each as a separate page.
    return mark_safe(
        f'<script defer src="{bootstrap_url}"></script>'
        f'<script src="{dispatcher_url}?v={short_hash(body)}"></script>'
        f'<script defer src="{escape(script_url)}" data-website-id="{escape(site_id)}"'
        f' data-before-send="pretixShopAnalyticsBeforeSend" data-exclude-hash="true"{performance_attr}></script>'
    )


@receiver(order_info_top, dispatch_uid='pretix_shop_analytics_order_info_top')
def inject_order_placed(sender, order, request=None, **kwargs):
    """Emit per-order data for bootstrap.js to pick up and fire `order_placed`.

    Emitted as `<script type="application/json">` — inert data, not executable
    JS — so it passes a strict CSP without `unsafe-inline`. bootstrap.js reads
    the element on init, dedupes via sessionStorage (so the event only fires on
    the *first* visit in a given browser session), and calls
    `shopAnalytics.track('order_placed', ...)`. The order code is used purely
    as a sessionStorage dedup key and never leaves the browser.

    Django's `json_script` does the encoding: `<script>` is a raw text element,
    so HTML-escaping the JSON would leave the browser with literal `&quot;` and
    make `JSON.parse` throw. `json_script` escapes `<`, `>` and `&` as JSON
    `\\u00XX` sequences instead, which parse fine and cannot close the element.
    """
    if not request or not _settings(order.event.organizer):
        return ''
    total = order.total
    if isinstance(total, Decimal):
        total = float(total)
    payload = {
        'key': f'pretix_shop_analytics_op_{order.code}',
        'total': total,
        'currency': order.event.currency,
    }
    return json_script(payload, element_id='pretix-shop-analytics-order')


# --- Server-side anonymous events --------------------------------------------

def _enqueue(organizer, event_name: str, payload: dict):
    s = _settings(organizer)
    if not s:
        return
    endpoint = s.get('shop_analytics_server_endpoint') or ''
    site_id = s.get('shop_analytics_site_id') or ''
    if not endpoint or not site_id:
        return
    send_analytics_event.apply_async(args=[endpoint, site_id, event_name, payload])


def _order_payload(order) -> dict:
    total = order.total
    if isinstance(total, Decimal):
        total = float(total)
    return {
        'total': total,
        'currency': order.event.currency,
    }


@receiver(order_paid, dispatch_uid='pretix_shop_analytics_order_paid')
def on_order_paid(sender, order, **kwargs):
    _enqueue(order.event.organizer, 'order_paid', _order_payload(order))


@receiver(order_canceled, dispatch_uid='pretix_shop_analytics_order_canceled')
def on_order_canceled(sender, order, **kwargs):
    _enqueue(order.event.organizer, 'order_canceled', _order_payload(order))


# --- Control panel nav -------------------------------------------------------

@receiver(nav_organizer, dispatch_uid='pretix_shop_analytics_nav')
def nav_organizer_link(sender, request=None, **kwargs):
    from django.urls import resolve
    url = resolve(request.path_info)
    return [{
        'label': _('Shop Analytics'),
        'url': reverse('plugins:pretix_shop_analytics:settings', kwargs={
            'organizer': request.organizer.slug,
        }),
        'active': url.namespace == 'plugins:pretix_shop_analytics',
        'icon': 'line-chart',
        'parent': reverse('control:organizer.edit', kwargs={
            'organizer': request.organizer.slug,
        }),
    }]
