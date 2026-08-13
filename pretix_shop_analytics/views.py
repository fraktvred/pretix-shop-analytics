from django.http import Http404, HttpResponse
from django.urls import reverse
from django.views import View

from pretix.base.models import Organizer
from pretix.control.views.organizer import OrganizerSettingsFormView

from .forms import DEFAULT_DISPATCHER_BODY, ShopAnalyticsForm
from .utils import short_hash


class ShopAnalyticsSettingsView(OrganizerSettingsFormView):
    form_class = ShopAnalyticsForm
    template_name = 'pretix_shop_analytics/settings.html'

    def get_success_url(self):
        return reverse('plugins:pretix_shop_analytics:settings', kwargs={
            'organizer': self.request.organizer.slug,
        })


class DispatcherJSView(View):
    def get(self, request, organizer, **kwargs):
        try:
            org = Organizer.objects.get(slug=organizer)
        except Organizer.DoesNotExist:
            raise Http404
        if not org.settings.get('shop_analytics_enabled'):
            raise Http404
        body = org.settings.get('shop_analytics_dispatcher_body') or DEFAULT_DISPATCHER_BODY
        js = (
            'window.shopAnalytics = window.shopAnalytics || {};'
            'window.shopAnalytics.track = function(name, props) {'
            f'{body}'
            '};'
        )
        response = HttpResponse(js, content_type='application/javascript; charset=utf-8')
        response['Cache-Control'] = 'public, max-age=31536000, immutable'
        response['ETag'] = f'"{short_hash(body)}"'
        return response
