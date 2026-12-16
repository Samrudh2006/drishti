"""Inbox on autopilot: what needs an answer, and a draft that cannot be sent."""

from __future__ import annotations

import inspect

import pytest

from drishti import inbox
from drishti.inbox import (
    Draft,
    Message,
    SendRefused,
    brief,
    draft_reply,
    refuse_to_send,
    triage,
    triage_one,
)


def message(sender: str = "Priya Sharma <priya@example.com>", subject: str = "Deck review",
            body: str = "Can you review the deck by tomorrow?", **kwargs: object) -> Message:
    return Message(message_id="m1", sender=sender, subject=subject, body=body, **kwargs)  # type: ignore[arg-type]


# -- triage -----------------------------------------------------------------


def test_a_question_from_a_person_needs_an_answer() -> None:
    item = triage_one(message())
    assert item.needs_reply
    assert item.urgent
    assert "asks something" in item.reason


def test_a_newsletter_does_not_need_an_answer() -> None:
    item = triage_one(message(sender="Weekly Digest <newsletter@site.com>", subject="This week",
                             body="Top stories you may like. Unsubscribe here."))
    assert not item.needs_reply


def test_a_no_reply_sender_is_never_work() -> None:
    item = triage_one(message(sender="no-reply@bank.com", subject="Your OTP",
                             body="Your one-time password is 448192. Do not share it."))
    assert not item.needs_reply


def test_a_receipt_is_read_not_answered() -> None:
    item = triage_one(message(sender="store@shop.com", subject="Your receipt",
                             body="Thanks for your order. Your receipt is attached."))
    assert not item.needs_reply
    assert "receipt" in item.reason


def test_a_tenglish_request_is_recognised() -> None:
    item = triage_one(message(subject="Report", body="ee report chudu, chey kavali repu"))
    assert item.needs_reply
    assert item.urgent


def test_a_bare_question_mark_ending_is_enough() -> None:
    item = triage_one(message(subject="Quick one", body="Are we still on for Friday"))
    assert not item.needs_reply  # no '?' and no asking phrase
    item = triage_one(message(subject="Quick one", body="Are we still on for Friday?"))
    assert item.needs_reply


def test_an_empty_message_is_not_work() -> None:
    assert not triage_one(Message("m", "a@b.com", "", "")).needs_reply


def test_urgent_answers_come_first() -> None:
    items = triage([
        message(subject="Later", body="No rush, when you get a chance, can you look?"),
        message(subject="Now", body="Please confirm today", received="2026-12-16T08:00:00"),
        message(sender="news@site.com", subject="News", body="Unsubscribe"),
    ])
    assert items[0].message.subject == "Now"
    assert items[-1].message.subject == "News"


# -- the brief --------------------------------------------------------------


def test_the_brief_says_how_many_need_him_and_that_nothing_is_sent() -> None:
    text = brief(triage([message(), message(subject="FYI", body="Just so you know")]))
    assert text.startswith("1 of 2 need an answer")
    assert "Nothing is sent until you say so." in text


def test_an_empty_inbox_says_so_plainly() -> None:
    assert brief([]) == "Nothing new in the inbox."


def test_an_inbox_with_no_work_says_that_instead_of_a_list() -> None:
    text = brief(triage([message(sender="news@site.com", subject="News", body="Unsubscribe")]))
    assert text == "1 new, none of them need an answer."


# -- the draft --------------------------------------------------------------


def test_a_draft_is_in_his_shape_and_ends_with_the_question() -> None:
    draft = draft_reply(message(), me="Samrudh", answer="Yes, I will review it tonight.")
    assert draft.subject == "Re: Deck review"
    assert draft.body.startswith("Hi Priya,")
    assert draft.body.rstrip().endswith("Samrudh")
    assert "Not sent. Say yes and I will send this one" in draft.render()


def test_a_draft_without_an_answer_names_the_gap_instead_of_inventing_one() -> None:
    draft = draft_reply(message(), me="Samrudh")
    assert "[what to say in reply]" in draft.body
    assert "Still to fill in: the reply itself" in draft.render()


def test_a_gap_the_model_could_not_fill_is_carried_into_the_draft() -> None:
    draft = draft_reply(message(), answer="Sure.", gaps=("the new date",))
    assert draft.gaps == ("the new date",)
    assert "the new date" in draft.render()


def test_the_draft_keeps_the_thread_so_a_reply_lands_in_it() -> None:
    draft = draft_reply(message(thread_id="t-9"))
    assert draft.thread_id == "t-9"
    assert draft.in_reply_to == "m1"


@pytest.mark.parametrize(("language", "greeting"), [("te", "నమస్కారం"), ("hi", "नमस्ते")])
def test_the_draft_greets_in_the_users_language(language: str, greeting: str) -> None:
    assert draft_reply(message(), language=language).body.startswith(greeting)


# -- the hard rule ----------------------------------------------------------


def test_nothing_in_this_module_can_send() -> None:
    """The rule is in the types, not in a comment: there is no send here."""
    public = [name for name in dir(inbox) if not name.startswith("_")]
    assert not [name for name in public if name.lower() in ("send", "send_reply", "deliver")]
    assert not [name for name in dir(Draft) if "send" in name.lower()]


def test_the_one_send_path_refuses() -> None:
    with pytest.raises(SendRefused):
        refuse_to_send(Draft(to="a@b.com", subject="s", body="b"))


def test_the_module_imports_no_mail_client() -> None:
    source = inspect.getsource(inbox)
    for forbidden in ("gmail", "smtplib", "imaplib", "send_message", "messages().send"):
        assert forbidden not in source, forbidden
