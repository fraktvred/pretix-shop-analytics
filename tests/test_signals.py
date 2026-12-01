from unittest.mock import MagicMock, patch


def make_request(organizer=None):
    request = MagicMock()
    if organizer is not None:
        request.organizer = organizer
    else:
        del request.organizer
    # pretix's SecurityMiddleware.process_request seeds this on every request;
    # add_to_response_csp_via_request() merges into it.
    request._csp_to_merge = {}
    return request


# --- inject_head -------------------------------------------------------------

def test_inject_head_no_organizer_returns_empty():
    from pretix_shop_analytics.signals import inject_head
    assert inject_head(sender=None, request=make_request(organizer=None)) == ''


def test_inject_head_disabled_returns_empty(organizer):
    from pretix_shop_analytics.signals import inject_head
    assert inject_head(sender=None, request=make_request(organizer)) == ''


def test_inject_head_missing_script_url_returns_empty(organizer):
    from pretix_shop_analytics.signals import inject_head
    organizer.settings.set('shop_analytics_enabled', True)
    organizer.settings.set('shop_analytics_site_id', 'site-1')
    assert inject_head(sender=None, request=make_request(organizer)) == ''


def test_inject_head_missing_site_id_returns_empty(organizer):
    from pretix_shop_analytics.signals import inject_head
    organizer.settings.set('shop_analytics_enabled', True)
    organizer.settings.set('shop_analytics_script_url', 'https://x/y.js')
    assert inject_head(sender=None, request=make_request(organizer)) == ''


def test_inject_head_enabled_emits_three_scripts(configured_organizer):
    from pretix_shop_analytics.signals import inject_head
    result = inject_head(sender=None, request=make_request(configured_organizer))
    assert 'https://analytics.example.com/script.js' in result
    assert 'data-website-id="site-123"' in result
    assert '/shop-analytics/dispatcher.js' in result
    # bootstrap.js comes from staticfiles, not from a plugin view
    assert 'pretix_shop_analytics/bootstrap.js' in result
    assert 'data-performance' not in result
    assert 'data-exclude-hash="true"' in result


def test_inject_head_on_custom_domain(configured_organizer, settings):
    # Custom organizer/event domains use a urlconf without plugin `urlpatterns`.
    from django.urls import set_urlconf

    from pretix_shop_analytics.signals import inject_head
    settings.SITE_URL = 'https://pretix.example.com'
    for urlconf in ('pretix.multidomain.organizer_domain_urlconf',
                    'pretix.multidomain.event_domain_urlconf'):
        set_urlconf(urlconf)
        try:
            result = inject_head(sender=None, request=make_request(configured_organizer))
        finally:
            set_urlconf(None)
        slug = configured_organizer.slug
        assert f'https://pretix.example.com/{slug}/shop-analytics/dispatcher.js' in result
        assert 'pretix_shop_analytics/bootstrap.js' in result


def test_inject_head_performance_enabled_sets_attribute(configured_organizer):
    from pretix_shop_analytics.signals import inject_head
    configured_organizer.settings.set('shop_analytics_performance_enabled', True)
    result = inject_head(sender=None, request=make_request(configured_organizer))
    assert 'data-performance="true"' in result


def test_inject_head_whitelists_analytics_origin_in_csp(configured_organizer):
    """The CSP must be extended from the request, not from `process_response`:
    the latter is an EventPluginSignal and never fires on organizer-level pages."""
    from pretix_shop_analytics.signals import inject_head
    request = make_request(configured_organizer)
    inject_head(sender=None, request=request)
    assert request._csp_to_merge == {
        'script-src': ['https://analytics.example.com'],
        'connect-src': ['https://analytics.example.com'],
    }


def test_inject_head_disabled_does_not_touch_csp(organizer):
    from pretix_shop_analytics.signals import inject_head
    request = make_request(organizer)
    inject_head(sender=None, request=request)
    assert request._csp_to_merge == {}


def test_inject_head_unconfigured_does_not_touch_csp(organizer):
    from pretix_shop_analytics.signals import inject_head
    organizer.settings.set('shop_analytics_enabled', True)
    request = make_request(organizer)
    inject_head(sender=None, request=request)
    assert request._csp_to_merge == {}


# --- inject_order_placed -----------------------------------------------------

def test_inject_order_placed_disabled(organizer, order):
    from pretix_shop_analytics.signals import inject_order_placed
    result = inject_order_placed(sender=order.event, order=order, request=make_request(organizer))
    assert result == ''


def test_inject_order_placed_enabled_emits_json_payload(configured_organizer, order):
    import json
    import re
    from pretix_shop_analytics.signals import inject_order_placed
    result = inject_order_placed(sender=order.event, order=order, request=make_request(configured_organizer))
    # Inert JSON, not executable JS — CSP-safe without `unsafe-inline`.
    assert 'type="application/json"' in result
    assert 'id="pretix-shop-analytics-order"' in result
    m = re.search(r'>(.*?)</script>', result, re.S)
    assert m, result
    # `<script>` is a raw text element, so the body must be parseable as-is —
    # HTML-escaping it would make JSON.parse throw in the browser.
    payload = json.loads(m.group(1))
    assert payload == {
        'key': 'pretix_shop_analytics_op_ABC12',
        'total': 42.0,
        'currency': 'EUR',
    }


def test_inject_order_placed_no_request(configured_organizer, order):
    from pretix_shop_analytics.signals import inject_order_placed
    assert inject_order_placed(sender=order.event, order=order, request=None) == ''


# --- server-side events ------------------------------------------------------

def test_on_order_paid_enqueues_task(configured_organizer, order):
    from pretix_shop_analytics.signals import on_order_paid
    with patch('pretix_shop_analytics.signals.send_analytics_event.apply_async') as m:
        on_order_paid(sender=order.event, order=order)
    m.assert_called_once()
    args = m.call_args.kwargs['args']
    assert args[0] == 'https://analytics.example.com/api/send'
    assert args[1] == 'site-123'
    assert args[2] == 'order_paid'
    assert args[3] == {'total': 42.0, 'currency': 'EUR'}


def test_on_order_paid_disabled_does_nothing(organizer, order):
    from pretix_shop_analytics.signals import on_order_paid
    with patch('pretix_shop_analytics.signals.send_analytics_event.apply_async') as m:
        on_order_paid(sender=order.event, order=order)
    m.assert_not_called()


def test_on_order_paid_missing_endpoint_does_nothing(organizer, order):
    from pretix_shop_analytics.signals import on_order_paid
    organizer.settings.set('shop_analytics_enabled', True)
    organizer.settings.set('shop_analytics_site_id', 'site-1')
    with patch('pretix_shop_analytics.signals.send_analytics_event.apply_async') as m:
        on_order_paid(sender=order.event, order=order)
    m.assert_not_called()


def test_on_order_canceled_enqueues_task(configured_organizer, order):
    from pretix_shop_analytics.signals import on_order_canceled
    with patch('pretix_shop_analytics.signals.send_analytics_event.apply_async') as m:
        on_order_canceled(sender=order.event, order=order)
    m.assert_called_once()
    assert m.call_args.kwargs['args'][2] == 'order_canceled'
