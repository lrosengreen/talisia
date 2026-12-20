"""The AI service that reads label photos, looks up conservation status and proofreads a
description.

All three jobs are done by a large language model reached over the internet. Talisia can
use Anthropic's Claude, which is what it was built with and what it uses unless told
otherwise, or OpenAI's GPT. Which one is a line in talisia.env, TALISIA_AI_SERVICE, and
the key for it is another: ANTHROPIC_API_KEY or OPENAI_API_KEY. Without the key for the
service chosen, none of the jobs is offered.

The two are asked the same thing in the same words and answer in the same fields; only
the call differs. label_reader.py, conservation.py and describer.py hold the words and
the fields, and this file holds the calls. Another service would be one more entry in
SERVICES and three more functions here.

OpenAI's client is not installed with the rest (see requirements.txt): a computer that
uses Claude has no need of it.
"""

import base64
import logging
import os

from django.conf import settings

log = logging.getLogger(__name__)

SERVICES = {
    "anthropic": {"name": "Anthropic's Claude", "key": "ANTHROPIC_API_KEY", "model": "claude-opus-5-5"},
    "openai": {"name": "OpenAI's GPT", "key": "OPENAI_API_KEY", "model": "gpt-6.3-astra"},
}

READ_SECONDS = 22.0     # a person is waiting at the page, and the web server gives up at 30
SEARCH_SECONDS = 240.0  # in the background
CONTINUATIONS = 3       # how often Claude may pick up a long search again


class Failed(Exception):
    """No answer came back. `why` is the kind of trouble, for the caller to put into words:
    key, permission, busy, slow, unreachable, other, or nothing (the service answered, but
    not with what was asked for)."""

    def __init__(self, why):
        super().__init__(why)
        self.why = why


def service():
    return SERVICES[settings.AI_SERVICE]


def name():
    """What the service is called on a page: Anthropic's Claude."""
    return service()["name"]


def key_name():
    """The line of talisia.env that holds the service's key."""
    return service()["key"]


def available():
    return bool(os.environ.get(key_name()))


def read_photo(instructions, request, jpeg, answer):
    """Show the service a photo and return what it says, as an `answer`."""
    return _call("read", instructions, request, jpeg, answer)


def search(instructions, question, answer, searches):
    """Have the service search the web, at most `searches` times, and return what it
    found, as an `answer`."""
    return _call("search", instructions, question, answer, searches)


def write(instructions, request, answer):
    """Have the service answer in a few lines, with no photo and no searching, and return
    them as an `answer`. Proofreading a description is the one use of it."""
    return _call("write", instructions, request, answer)


def _call(job, *details):
    """Do one job with the service chosen, turning its errors into Failed.

    The two services' clients are made by the same tool and name their errors alike, so
    one list serves both.
    """
    if settings.AI_SERVICE == "openai":
        import openai as client
    else:
        import anthropic as client
    try:
        found, response = _ASK[settings.AI_SERVICE, job](client, service()["model"], *details)
    except client.AuthenticationError:
        log.error("%s: the API key was rejected.", name())
        raise Failed("key")
    except client.PermissionDeniedError as problem:
        log.error("%s: permission denied: %s", name(), problem.message)
        raise Failed("permission")
    except client.RateLimitError as problem:
        # Also what an account that has run out of credit is told.
        log.warning("%s: too many requests, or no credit left: %s", name(), problem.message)
        raise Failed("busy")
    except client.APITimeoutError:
        raise Failed("slow")
    except client.APIConnectionError:
        raise Failed("unreachable")
    except client.APIStatusError as problem:
        log.error("%s failed (%s): %s", name(), problem.status_code, problem.message)
        raise Failed("other")
    if found is None:
        raise Failed("nothing")
    usage = response.usage
    log.info("%s (%s) answered: %s tokens in, %s out.", name(), response.model, usage.input_tokens, usage.output_tokens)
    return found


# Each of these returns the answer, or None if there is none, and the whole response.

def _anthropic_read(anthropic, model, instructions, request, jpeg, answer):
    response = anthropic.Anthropic(timeout=READ_SECONDS, max_retries=0).beta.messages.parse(
        model=model,
        max_tokens=16000,
        # If Claude's safety filters wrongly decline a request, retry it on the model
        # Anthropic recommends, within the same call.
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        output_config={"effort": "low"},
        system=instructions,
        messages=[{
            "role": "user",
            "content": [
                {"type": "image", "source": {
                    "type": "base64", "media_type": "image/jpeg",
                    "data": base64.standard_b64encode(jpeg).decode("ascii"),
                }},
                {"type": "text", "text": request},
            ],
        }],
        output_format=answer,
    )
    if response.stop_reason == "refusal":
        log.warning("Claude declined to read a photo.")
        return None, response
    return response.parsed_output, response


def _anthropic_write(anthropic, model, instructions, request, answer):
    response = anthropic.Anthropic(timeout=READ_SECONDS, max_retries=0).beta.messages.parse(
        model=model,
        max_tokens=16000,
        betas=["server-side-fallback-2026-07-01"],  # as for a photo
        fallbacks="default",
        output_config={"effort": "low"},
        system=instructions,
        messages=[{"role": "user", "content": request}],
        output_format=answer,
    )
    if response.stop_reason == "refusal":
        log.warning("Claude declined to write.")
        return None, response
    return response.parsed_output, response


def _anthropic_search(anthropic, model, instructions, question, answer, searches):
    client = anthropic.Anthropic(timeout=SEARCH_SECONDS, max_retries=2)
    messages = [{"role": "user", "content": question}]
    for _ in range(CONTINUATIONS + 1):
        response = client.beta.messages.parse(
            model=model,
            max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"],  # as for a photo
            fallbacks="default",
            output_config={"effort": "medium"},
            system=instructions,
            tools=[{"type": "web_search_20260209", "name": "web_search", "max_uses": searches}],
            messages=messages,
            output_format=answer,
        )
        if response.stop_reason != "pause_turn":
            break
        # A long search stops part-way. Sending it back as it is makes the server go on.
        messages = [messages[0], {"role": "assistant", "content": response.content}]
    if response.stop_reason != "end_turn":
        log.warning("Claude stopped a search without an answer (stop reason %s).", response.stop_reason)
        return None, response
    return response.parsed_output, response


def _openai_read(openai, model, instructions, request, jpeg, answer):
    response = openai.OpenAI(timeout=READ_SECONDS, max_retries=0).responses.parse(
        model=model,
        max_output_tokens=16000,
        reasoning={"effort": "low"},
        instructions=instructions,
        input=[{
            "role": "user",
            "content": [
                {"type": "input_image", "image_url": "data:image/jpeg;base64," + base64.standard_b64encode(jpeg).decode("ascii")},
                {"type": "input_text", "text": request},
            ],
        }],
        text_format=answer,
    )
    return _openai_answer(response), response


def _openai_write(openai, model, instructions, request, answer):
    response = openai.OpenAI(timeout=READ_SECONDS, max_retries=0).responses.parse(
        model=model,
        max_output_tokens=16000,
        reasoning={"effort": "low"},
        instructions=instructions,
        input=request,
        text_format=answer,
    )
    return _openai_answer(response), response


def _openai_search(openai, model, instructions, question, answer, searches):
    response = openai.OpenAI(timeout=SEARCH_SECONDS, max_retries=2).responses.parse(
        model=model,
        max_output_tokens=16000,
        reasoning={"effort": "medium"},
        instructions=instructions,
        input=question,
        tools=[{"type": "web_search"}],
        max_tool_calls=searches,
        text_format=answer,
    )
    return _openai_answer(response), response


def _openai_answer(response):
    if response.status != "completed":
        log.warning("GPT stopped without an answer (status %s).", response.status)
        return None
    return response.output_parsed  # None if it declined


_ASK = {
    ("anthropic", "read"): _anthropic_read,
    ("anthropic", "search"): _anthropic_search,
    ("anthropic", "write"): _anthropic_write,
    ("openai", "read"): _openai_read,
    ("openai", "search"): _openai_search,
    ("openai", "write"): _openai_write,
}
