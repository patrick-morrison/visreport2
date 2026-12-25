import logging
import re
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.forms import PasswordResetForm
from django.contrib.auth.models import User
from django.core import signing
from django.core.cache import cache
from django.core.mail import send_mail
from django.db import transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from . import guide_sites

_mailer = ThreadPoolExecutor(max_workers=1)


def _signer(user):
    # A successful login changes last_login, invalidating every outstanding link.
    state = (user.pk, user.username, user.email, user.last_login, user.get_session_auth_hash())
    return signing.TimestampSigner(salt='report.email_login:' + repr(state))


def _send(email, body):
    try:
        send_mail('Your Vis Report login', body, None, [email])
    except Exception:
        logging.getLogger(__name__).error('Could not send login email')


@require_POST
@never_cache
def request_link(request):
    change = guide_sites.intent(request.POST.get('next'))
    form = PasswordResetForm(request.POST)
    if form.is_valid():
        email = form.cleaned_data['email']
        key = 'login-email:' + sha256(email.casefold().encode()).hexdigest()
        if cache.add(key, True, 60):
            site = re.fullmatch(r'/([-a-zA-Z0-9_]{1,3})#reports', request.POST.get('next', ''))
            purpose = f'login.{site[1]}' if site else 'login'
            if change:
                purpose = 'guide.' + '.'.join(change)
            links = []
            recipient = None
            for user in form.get_users(email):
                if user.is_staff or user.is_superuser:
                    continue
                recipient = recipient or user.email
                token = _signer(user).sign(purpose)
                path = reverse('email_confirm', args=[user.pk, token])
                links.append(f'{user.username}\n{request.build_absolute_uri(path)}')
            if links:
                # Limit outbound mail on the single web worker. Keep delivery off the request.
                if any(cache.add(f'login-slot:{i}', True, 60) for i in range(20)):
                    body = 'Choose your Vis Report account. Each link works once for 15 minutes.\n\n'
                    body += '\n\n'.join(links)
                    body += '\n\nIf you didn’t request this email, you can ignore it.'
                    body += '\nStaff and admin accounts use password login.'
                    _mailer.submit(_send, recipient, body)
    return render(request, 'registration/email_sent.html', {'next': request.POST.get('next') if change else None})


@require_http_methods(['GET', 'POST'])
@never_cache
@transaction.atomic
def confirm(request, pk, token):
    # Mail scanners can follow GETs. Only a confirmed POST consumes the link.
    key = f'email-login:{pk}'
    opening = token != 'confirm'
    if not opening:
        token = request.session.get(key, '')
    users = User.objects.filter(is_active=True, is_staff=False, is_superuser=False)
    if request.method == 'POST':
        users = users.select_for_update()
    user = users.filter(pk=pk).first() if pk <= 2147483647 else None
    change = None
    if user and user.has_usable_password() and user.email:
        try:
            purpose = _signer(user).unsign(token, max_age=900)
            target = re.fullmatch(r'login(?:[.]([-a-zA-Z0-9_]{1,3}))?', purpose)
            if purpose.startswith('guide.'):
                change = guide_sites.intent('/guide?save=' + purpose[6:])
            if not target and not change:
                user = None
        except signing.BadSignature:
            user = None
    else:
        user = None
    if opening:
        # Keep credentials out of the page URL before loading site assets or analytics.
        if user:
            request.session[key] = token
        response = redirect('email_confirm', pk=pk if user else 0, token='confirm')
        response['Referrer-Policy'] = 'no-referrer'
        return response
    if user and request.method == 'POST':
        request.session.pop(key, None)
        login(request, user)
        messages.info(request, 'login_email_success', extra_tags='outcome')
        if change:
            return guide_sites.after_login(request, change)
        if target[1]:
            site = reverse('detail_site', args=[target[1]])
            return redirect(site + '#reports')
        return redirect('home')
    return render(request, 'registration/email_confirm.html', {'account': user, 'saving': guide_sites.label(change)})
