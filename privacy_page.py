"""The privacy policy, served at /privacy to anyone, signed in or not.

Server-rendered rather than a page in the SPA, for two reasons. It has to be
readable before an account exists (an invitee deciding whether to sign up, or
the consent page of a connected app linking to it), and the SPA shell sends
anyone without a session to /login. And a policy is a document that should
load with no JavaScript at all.

The contact line reads NEURAL_LOG_CONTACT_EMAIL at request time. There is no
default address: an instance without one says to contact the person who invited
you, which is true of every Neural Log account, since sign-up needs an invite.
"""
import os

from flask import Blueprint, render_template

import mailer

privacy_bp = Blueprint('privacy', __name__)

#: Shown on the page. Change it, and add a line under "Changes to this policy",
#: whenever the policy's substance changes.
EFFECTIVE_DATE = '2026-12-21'


def init_privacy(app):
    app.register_blueprint(privacy_bp)


#: What each sending address sends, for the Email section. The addresses
#: themselves come from mailer, so the page follows NEURAL_LOG_EMAIL_DOMAIN.
EMAIL_SENDERS = (
    ('hello', 'Invitations, confirming your address, and a welcome', 'No: account email'),
    ('security', 'Password resets, password and email changes, and a new connected app',
     'No: security email'),
    ('update', 'Notices about your account, like a deletion you asked for', 'No: account email'),
    ('letter', 'Your weekly letter, as a link or in full', 'Yes: off, link only, or full letter'),
    ('news', 'Occasional news about new features', 'Yes'),
)


def email_senders():
    return [{'address': f'{sender}@{mailer.domain()}', 'sends': sends, 'choice': choice}
            for sender, sends, choice in EMAIL_SENDERS]


def contact_email():
    return (os.environ.get('NEURAL_LOG_CONTACT_EMAIL') or '').strip()


@privacy_bp.route('/privacy')
def privacy_policy():
    return render_template('privacy.html', contact_email=contact_email(),
                           effective_date=EFFECTIVE_DATE, email_senders=email_senders())
