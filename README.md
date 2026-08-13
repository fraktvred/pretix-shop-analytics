# pretix-shop-analytics

A pretix plugin that forwards shop, cart and checkout events to a configurable
analytics endpoint. Defaults to [Umami](https://umami.is/) but the dispatcher
body is editable so it works with Plausible, GA4 or anything else that exposes
a JS `track(name, props)` shape.

The plugin is designed to close the funnel between a marketing website and a
pretix ticket shop:

1. The website generates an anonymous visitor UUID (e.g. in `localStorage`).
2. When linking to the ticket shop the website appends `?uid=<UUID>`.
3. This plugin reads that `uid` on arrival, calls `umami.identify(uid)`, and
   fires further events on cart and checkout interactions.
4. Server-side events (`order_paid`, `order_canceled`) are sent **anonymously**
   via Celery → analytics HTTP API. No order code, no email, no `uid` ever
   reaches the order record.

## Events emitted

| Event | Source | Carries `uid`? | Payload |
|---|---|---|---|
| `shop_pageview` | browser | yes (via `umami.identify`) | path |
| `add_to_cart` | browser | yes | — |
| `remove_from_cart` | browser | yes | — |
| `cart_cleared` | browser | yes | — |
| `checkout_started` | browser | yes | path |
| `order_placed` | browser (confirmation page) | yes | total, currency |
| `order_paid` | server (Celery) | no | total, currency |
| `order_canceled` | server (Celery) | no | total, currency |

## Installation (dev)

Requires **pretix ≥ 2026.7.0** — the plugin whitelists the analytics origin in
pretix's CSP via `add_to_response_csp_via_request()`, which older releases don't
have. On those, presale pages without an event context (shop index, customer
account) would load the analytics script only to have the browser block it.

```bash
pip install -e .
```

Then enable **Shop Analytics** on the organizer in the pretix control panel
and configure script URL, site id and the server endpoint.

## Brittle surface

The browser-side listeners match on the endpoints pretix's stock cart and
checkout forms POST to (`form[action*="/cart/add"]`, `form[action$="/cart/remove"]`,
`form[action$="/cart/clear"]`, `form[action$="/checkout/start"]`). If pretix ships
a major frontend rewrite these need to be updated. They are isolated in the
`SELECTORS` block of `static/pretix_shop_analytics/bootstrap.js`.
