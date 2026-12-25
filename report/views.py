from datetime import timedelta
from django.shortcuts import get_object_or_404, render, redirect
from djgeojson.views import GeoJSONLayerView
from django.http import JsonResponse, HttpResponse
from django.urls import reverse_lazy
from django.views import generic
from django.views.generic.edit import FormMixin
from .models import *
from report.models import *
from .forms import *
from django.contrib import messages
from django.contrib.auth import authenticate, login
from django.contrib.auth.views import LoginView, redirect_to_login
from django.contrib.auth.models import User
from django.utils import timezone
from outlook.models import Switch
from outlook.rules import water_body
from . import guide_sites
from weather.views import saved_charts


# Create your views here.

def home(request):
    return render(request, 'report/map.html')

def about(request):
    return render(request, 'report/about.html')

class PasswordLogin(LoginView):
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['saving'] = guide_sites.label(guide_sites.intent(self.get_redirect_url()))
        return context

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.info(self.request, 'login_password_success', extra_tags='outcome')
        change = guide_sites.intent(self.get_redirect_url())
        return guide_sites.after_login(self.request, change) if change else response

    def form_invalid(self, form):
        messages.info(self.request, 'login_password_invalid', extra_tags='outcome')
        return super().form_invalid(form)


class detail_site(FormMixin, generic.DetailView):
    model = Site
    form_class = ReportForm
    template_name = 'report/detail_site.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        reports = self.object.reports()
        now = timezone.now()
        cutoff = now - timedelta(days=7)
        context['reports'] = reports
        context['needs_report'] = not any(cutoff < report.date <= now for report in reports)
        context['has_outlook'] = water_body(self.object.slug) is not None and Switch.is_on()
        return context
    def post(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            messages.info(request, 'report_login_required', extra_tags='outcome')
            return redirect_to_login(request.path + '#reports', login_url='login')
        filled_form = ReportForm(request.POST)
        if filled_form.is_valid():
            report = Report()
            report.date = filled_form.cleaned_data['date']
            self.site = get_object_or_404(Site, slug=self.kwargs['slug'])
            report.site = self.site
            report.conditions = filled_form.cleaned_data['conditions']
            report.comments = filled_form.cleaned_data['comments']
            report.visibility = filled_form.cleaned_data['visibility']
            report.user = request.user
            report.save()
            messages.info(request, 'report_saved', extra_tags='outcome')
            return redirect('detail_site', self.site.slug)
        messages.info(request, 'report_invalid', extra_tags='outcome')
        self.object = self.get_object()
        return self.form_invalid(filled_form)


class list_reports(generic.ListView):
    paginate_by = 100
    model = Report
    template_name = "report/list_reports.html"
        
    def get_queryset(self):
        return Report.objects.exclude(site__region1='newcastle').select_related('site', 'user').order_by('-date', '-pk')

class guide(generic.ListView):
    model = Report
    template_name = "report/guide.html"

    def get_context_data(self, **kwargs):
        sites = guide_sites.choices()
        options = {
            'sites': sites,
            'tabs': guide_sites.tabs(self.request.user, sites),
            'selection': self.request.session.pop('guide_selection', None),
        }
        options['forecasts'] = saved_charts(options['tabs']) if self.request.user.is_authenticated else {}
        return super().get_context_data(has_outlook=Switch.is_on(), guide_options=options, **kwargs)

    def post(self, request):
        if 'add_site' in request.POST:
            code = request.POST['add_site']
            if not guide_sites.available().filter(site_id=code).exists():
                return HttpResponse(status=400)
            if request.user.is_authenticated:
                return guide_sites.after_login(request, ('add', code))
            request.session['guide_selection'] = {'site': code, 'saved': False}
            return redirect('guide')
        if not request.user.is_authenticated:
            return JsonResponse({}, status=401)
        change = guide_sites.intent(request.POST.get('next'))
        if not change:
            return JsonResponse({}, status=400)
        tabs = guide_sites.save(request.user, change)
        if not tabs:
            return JsonResponse({}, status=409)
        return JsonResponse({'tabs': tabs})

    def get_queryset(self):
        seven_day_before = timezone.now() - timedelta(days=7)
        recent_reports = Report.objects.filter(date__gte=seven_day_before).select_related('site', 'user')
        recent_reports = recent_reports.exclude(site__region1='newcastle')
        return recent_reports


class delete_report(generic.DeleteView):
    model = Report
    def get_success_url(self):
        return reverse_lazy('detail_site', kwargs={'slug': self.object.site.slug})

class sites_display_geojson(GeoJSONLayerView):
    model = Site
    precision = 4
    geometry_field = 'location'
    properties = ('name', 'last_report')

class sites_json(GeoJSONLayerView):
    model = Site
    precision = 4
    geometry_field = 'location'
    properties = ('name', 'slug', 'description','date_added','region1','region2')

def reports_json(request):
   data=list(Report.objects.values())
   return JsonResponse(data,safe=False)


#User views
class SignUp(generic.CreateView):
    form_class = UserCreationForm
    success_url = reverse_lazy('home')
    template_name = "registration/signup.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        url = self.request.GET.get('next')
        if guide_sites.intent(url) or guide_sites.report_target(url):
            context.update(next=url, saving=guide_sites.label(guide_sites.intent(url)))
        return context

    def form_valid(self, form):
        view = super(SignUp, self).form_valid(form)
        username, password = form.cleaned_data.get(
            'username'), form.cleaned_data.get('password1')
        user = authenticate(username=username, password=password)
        login(self.request, user)
        change = guide_sites.intent(self.request.GET.get('next'))
        if change:
            return guide_sites.after_login(self.request, change)
        target = guide_sites.report_target(self.request.GET.get('next'))
        return redirect(target) if target else view

def account(request):
    form = PreferencesForm
    user = get_object_or_404(User, pk=request.user.pk)
    reports = Report.objects.all().filter(user=user)
    if request.method == 'POST':
        filled_form = PreferencesForm(request.POST, instance=user)
        if filled_form.is_valid():
            filled_form.save()
            return redirect('account')
    return render(request, 'registration/account.html',
     {'user': request.user,
     'reports' : reports,
     'form' : form(initial={'email': user.email,
     'username':user.username},)
    })

