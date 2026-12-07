"""Main-Agent: one turn of the conversation.

The code decides what happens (which values are valid, what is asked next,
when to search). The LLM reads free text and writes the replies.

    read the message  →  ask for the next missing field      (AG05, AG06)
                      →  or have an assumed value confirmed
                      →  or search and explain                (AG07)
                      →  or go on from door to door          (agent/door_to_door.py)
                         and plan the days there              (agent/day_plan.py, day_ways.py)
                      →  or just answer, if nothing changed

If the LLM fails while it only words a reply, the user still gets the answer
the code wrote (the draft): the facts are all there, only the sentence around
them is plainer. If it fails while reading the message, the turn fails.

There is a third way to run a turn, and it is the default when the LLM can
call tools: the LLM decides what is done (agent/agent_loop.py, AGENT_MODE=agent).
Then nothing of the order above applies; the code only offers tools, computes,
stores and checks. The rest of this text describes the other two modes.

Once a connection is chosen and the LLM can call tools, it leads the
conversation (agent/conversation.py): it writes the sentence before and the
question after the facts, and searches for places with the tools of the MCP
server. The code still does everything that can be computed and still shows
every fact. Without tools, or if that step fails, the fixed questions of
door_to_door.py and day_plan.py are used: that is the path of all tests that
run without an LLM.

Everything the LLM reads from a message ends up in exactly one of three
places: in the trip state, in `rejected` with a reason the user is told, or in
`note`. Nothing is dropped silently; `Reading.dropped` exists to prove that in
tests and test conversations.
"""

import datetime
import logging
from dataclasses import dataclass, field

from django.conf import settings

from agent import agent_loop, conversation, day_plan, day_ways, door_to_door, optimizer, places, prompts, texts
from agent.planner_client import PlannerUnavailable
from agent.toolbox import McpToolBox, ToolError
from llm import LLMError, Message
from planning.itinerary import ACCOMMODATION, HOME, MAIN, Itinerary
from planning.trip_state import CONFIRMED, INFERRED, ONE_WAY, REQUIRED_FIELDS, ROUND_TRIP, TripState

logger = logging.getLogger(__name__)

# How many earlier messages the LLM sees.
HISTORY_LENGTH = 8

# Fields the user can take back ("budget doesn't matter", "any number of stops").
CLEARABLE = ("budget", "max_stops", "return", "departure", "origin", "destination", "travelers")
# Parts of the flat LLM answer and the trip-state field they belong to.
_PARTS = {
    "departure_earliest": "departure", "departure_latest": "departure",
    "return_earliest": "return", "return_latest": "return",
    "budget_amount": "budget", "budget_basis": "budget",
    "one_way": "trip_type",
}


@dataclass
class Turn:
    reply: str
    #: Search result for the frontend, or None if the agent did not search.
    result: dict | None
    #: Fields whose new values were invalid and not taken over, with the reason.
    rejected: dict[str, str]
    #: A list of sights, restaurants or accommodation offered with this reply, or None.
    suggestions: dict | None = None
    #: True if the LLM failed while wording the reply and the code's own text was sent.
    used_draft: bool = False
    #: Ways the user can choose from with a click, see door_to_door.choices_for.
    choices: list = field(default_factory=list)


@dataclass
class Reading:
    """What the LLM took from one user message and what became of it."""

    rejected: dict[str, str] = field(default_factory=dict)
    intent: str = "trip_info"
    note: str | None = None
    #: What the LLM returned, as trip-state changes (for checks and logs).
    changes: dict = field(default_factory=dict)
    #: Fields the LLM returned that are neither in the state nor rejected.
    #: Must always be empty; anything here is a bug in the code, not in the LLM.
    dropped: list[str] = field(default_factory=list)
    #: Answers about the way from door to door (choice, addresses, means of
    #: transport). They are not trip-state fields; door_to_door.advance uses them.
    extras: dict = field(default_factory=dict)


def handle_message(
    state: TripState,
    text: str,
    *,
    history: list[Message],
    llm,
    planner,
    today: datetime.date | None = None,
    previous_state: dict | None = None,
    searched_before: bool = False,
    itinerary: Itinerary | None = None,
    journeys: list[dict] | tuple = (),
    selected_journey: str | None = None,
    suggestions: dict | None = None,
    suggestions_fresh: bool = False,
    picked_place: str | None = None,
    focus_date: str | None = None,
    way_choices: dict | None = None,
    clicked: dict | None = None,
    toolbox=None,
) -> Turn:
    """Process one user message. `state` is changed in place; saving is the caller's job.

    `previous_state` is the state before this request (before form fields were
    applied); together with `searched_before` it tells whether a new search
    would show anything new.

    `itinerary` is the trip from door to door (changed in place, saved by the
    caller), `journeys` the connections of the last search the user can pick
    from, `selected_journey` the ID of one they clicked. Without an itinerary
    the agent only searches.

    `suggestions` is the last list of sights, restaurants or accommodation the
    agent offered (`suggestions_fresh`: with its latest reply), `picked_place`
    the ID of a place of that list the user clicked. `focus_date` is the day
    the user has open in the plan; a message that names no day is about it.
    `clicked` is what the user did in the plan instead of writing it: day-plan
    answers as `day_plan.end_answers` or `day_plan.entry_answers` return them.
    """
    today = today or datetime.date.today()
    before = previous_state if previous_state is not None else state.to_dict()
    # Values set in the form (the caller applied them before this call). They
    # are known before the message is read, so a short answer such as "so"
    # or "passt" is read against them and the next question skips them.
    form = state.to_dict()
    form_changes = [name for name in form if form[name] != before.get(name)]
    journeys = list(journeys)
    if itinerary is not None and agent_loop.enabled(llm):
        # The LLM decides what is done, with tools (agent/agent_loop.py). Nothing
        # below this line runs: no fixed reading step, no fixed order of questions.
        return agent_loop.run(
            state=state, text=text, history=history, llm=llm, planner=planner,
            toolbox=toolbox or McpToolBox(), itinerary=itinerary, journeys=journeys,
            suggestions=suggestions, today=today, previous_state=previous_state,
            selected_journey=selected_journey, picked_place=picked_place, way_choices=way_choices,
            clicked=clicked, tab_day=focus_date,
        )
    # The entry the last reply asked the time for. The question is open for
    # this one turn only: whatever the user says now, it is closed afterwards.
    awaiting, awaiting_pick, asked_topic, talked = None, None, None, None
    # The day open in the plan, as the browser sent it.
    tab_day = focus_date
    if itinerary is not None:
        awaiting, itinerary.awaiting_time = itinerary.awaiting_time, None
        awaiting_pick, itinerary.awaiting_pick = itinerary.awaiting_pick, None
        asked_topic, itinerary.asked_topic = itinerary.asked_topic, None
        # The day the last reply was about is what "Nummer 2" or "und danach?"
        # refers to now, before the day that happens to be open in the plan.
        talked, itinerary.talk_day = itinerary.talk_day, None
        focus_date = talked or focus_date
    # Whether the LLM leads the conversation in this turn (see the module text).
    leading = itinerary is not None and MAIN in itinerary.routes and conversation.enabled(llm)
    reading = Reading()
    if text:
        reading = read_message(
            state, text, history=history, llm=llm, today=today, catalog=places.catalog(planner),
            pending=_pending(
                itinerary, journeys, suggestions_fresh, awaiting, awaiting_pick,
                asked_topic if leading else None, leading,
            ),
            entries=day_plan.entries(itinerary) if itinerary is not None else (),
            # When the LLM leads, the open tab is no silent default: it asks for the day.
            focus_date=talked if leading else focus_date,
            stay=itinerary.stay() if itinerary is not None else None,
        )
    # Ways the user clicked in the chat count like "Variante 2" or "Taxi" said in words.
    reading.extras.update(door_to_door.way_answers(way_choices))
    # So do clicks in the plan: a time for an entry, where a day starts and ends.
    reading.extras.update(clicked or {})
    # A click reaches the LLM as the sentence the chat shows for it.
    said = text or (day_plan.click_text(clicked) if clicked else "") or door_to_door.click_text(way_choices)
    after = state.to_dict()
    changed = after != before
    if itinerary is not None:
        # Another city to fly from or to: the address given there no longer fits.
        for name, role in (("origin", HOME), ("destination", ACCOMMODATION)):
            if after[name]["value"] != (before.get(name) or {}).get("value"):
                itinerary.drop_place(role)
                if role == ACCOMMODATION:
                    # Another destination: the plans for the days there are gone too.
                    itinerary.items.clear()
                    itinerary.day_ends.clear()
    if form_changes:
        # Tell the reply step what the user set in the form, so it confirms it.
        form_note = (
            "Der Nutzer hat im Formular geändert: "
            + ", ".join(texts.FIELD_LABELS[name] for name in form_changes)
            + ". Bestätige das kurz und frage nicht danach."
        )
        reading.note = f"{form_note} {reading.note}" if reading.note else form_note

    def reply(task: str, facts: dict, draft: str) -> str:
        """Let the LLM write the reply from facts; `draft` is the answer without an LLM."""
        instruction = prompts.reply_instruction(
            task=task, facts=facts, user_text=said, note=reading.note, rejected=reading.rejected
        )
        if reading.rejected:
            draft = texts.rejected(list(reading.rejected)) + draft
        try:
            answer = llm.chat(
                [*history[-HISTORY_LENGTH:], Message("user", instruction)],
                system=prompts.reply_system(state=state.to_dict()),
                fallback=draft,
            )
        except LLMError as error:
            # The message is read and the work is done; only the wording failed.
            logger.warning("LLM failed while wording the reply, the draft is sent: %s", type(error).__name__)
            flags["used_draft"] = True
            answer = draft
        return " ".join(answer.split())

    flags = {"used_draft": False}

    def turn(reply_text: str, result: dict | None, suggestions: dict | None = None) -> Turn:
        return Turn(reply_text, result, reading.rejected, suggestions, flags["used_draft"])

    # 1. Something required is missing: ask for it, one field at a time.
    missing = state.missing_required_fields()
    if missing:
        task = prompts.TASK_ASK.format(label=texts.FIELD_LABELS_EN[missing[0]])
        return turn(reply(task, {}, texts.QUESTIONS[missing[0]]), None)

    # 2. A required value was only assumed: have it confirmed before searching.
    assumed = [name for name in REQUIRED_FIELDS if state.provenance(name) == INFERRED]
    if assumed:
        facts = {"assumed": {name: state.value(name) for name in assumed}}
        draft = texts.confirmation(state, assumed)
        return turn(reply(prompts.TASK_CONFIRM, facts, draft), None)

    search_request = build_search_request(state)

    # 3. The search is done and unchanged: go on from door to door. The user
    #    picks a connection, then gives the addresses; the ways are planned
    #    for the chosen connection only.
    if itinerary is not None and searched_before and not changed:
        stay_before = itinerary.places.get(ACCOMMODATION)
        # An accommodation picked from a list of the agent becomes the place to stay.
        chosen_stay, stay_problem = day_plan.stay_pick(reading.extras, suggestions, picked_place)
        step = door_to_door.advance(
            itinerary, reading.extras, journeys=journeys, state=state, planner=planner,
            selected_id=selected_journey, chosen_stay=chosen_stay,
        )
        # With the connection chosen in this very turn the LLM can lead from here on.
        leading = MAIN in itinerary.routes and conversation.enabled(llm)
        answers = reading.extras
        if leading:
            # Searching for places is the LLM's part now: it has the tools for it.
            answers = {name: value for name, value in answers.items() if name not in conversation.SEARCH_KEYS}
        # The days of the stay: appointments, lists of places, picks, changes.
        days = day_plan.advance(
            itinerary, answers, state=state, planner=planner,
            suggestions=suggestions, picked_id=picked_place,
            # When the LLM leads, a missing day is asked for instead of taken from the open tab.
            focus_date=talked if leading else focus_date,
            awaiting=awaiting, awaiting_pick=awaiting_pick,
        )
        if stay_problem:
            if days is None:
                days = day_plan.DayStep()
            days.problems["picked_place"] = stay_problem
        # A time that belongs to nothing must not vanish silently: the user is
        # told that it was not used, and the LLM cannot claim that it was.
        if days is None and "plan_time" in reading.extras and itinerary.stay() is not None:
            reading.rejected["plan_time"] = (
                f"The time {reading.extras['plan_time']} was not stored: it is not clear which entry "
                "of which day it is for. Ask what the time is for."
            )
        # The ways between the entries of a day: planned for every day that
        # changed, and for all days after another accommodation.
        replanned = False
        if itinerary.stay() is not None:
            stale = bool(itinerary.items) and itinerary.places.get(ACCOMMODATION) != stay_before
            failed = day_ways.plan_missing(itinerary, planner)
            replanned = stale and not failed and bool(itinerary.day_ways)
            if failed and days is not None and any(date in failed for date in days.dates):
                days.problems["day_ways"] = (
                    "The ways between the entries could not be planned right now. "
                    "They are tried again with the next message."
                )
        if days is not None and days.pending_pick:
            itinerary.awaiting_pick = days.pending_pick

        def blocks() -> list[str]:
            """What the code shows for this turn: door to door first, then the days and their ways."""
            found = [*(step.details if step is not None else []), *(days.details if days is not None else [])]
            for date in sorted(days.dates if days is not None else []):
                stops, left_out = day_ways.chain(itinerary, date)
                ways = texts.day_ways(
                    date, itinerary.day_ways.get(date, []), left_out,
                    stay_known=ACCOMMODATION in itinerary.places,
                    open_start=not itinerary.at_stay(date, "start"),
                    open_end=not itinerary.at_stay(date, "end"),
                    timed=len(stops),
                    next_door=day_ways.next_door(itinerary, date),
                )
                if ways and itinerary.day_items(date):
                    found.append(ways)
            if replanned:
                found.append(texts.DAY_WAYS_REPLANNED)
            return found

        if leading:
            for part in (step, days):
                if part is not None:
                    reading.rejected.update(part.problems)
            led = _led_by_llm(
                llm=llm, toolbox=toolbox, state=state, itinerary=itinerary, history=history, text=said,
                suggestions=suggestions, step=step, days=days, blocks=blocks(), rejected=reading.rejected,
                tab_day=tab_day, talked=talked, asked_before=asked_topic,
            )
            if led is not None:
                answer = turn(led["reply"], None, led["suggestions"])
                answer.choices = step.choices if step is not None else []
                return answer
            # The LLM or its tools failed: the list the code can make itself, with the fixed texts.
            wanted = {name: value for name, value in reading.extras.items()
                      if name in (*conversation.SEARCH_KEYS, "plan_date", "plan_time")}
            if "suggest_kind" in wanted:
                listed = day_plan.advance(
                    itinerary, wanted, state=state, planner=planner, suggestions=suggestions,
                    focus_date=focus_date,
                )
                if listed is not None:
                    if days is None:
                        days = listed
                    else:
                        days.details += listed.details
                        days.problems.update(listed.problems)
                        days.suggestions, days.closing = listed.suggestions, listed.closing
                        days.done += listed.done

        if days is not None:
            # The one day this reply is about: an entry of it changed, or a list is for it.
            about = set(days.dates)
            if days.suggestions and days.suggestions.get("date"):
                about.add(days.suggestions["date"])
            if len(about) == 1:
                itinerary.talk_day = about.pop()
            reading.rejected.update(days.problems)
            if step is not None:
                reading.rejected.update(step.problems)
            details = [part for part in blocks() if part != texts.DAY_WAYS_REPLANNED]
            if details:
                answer = reply(prompts.TASK_DAY, {"done": days.done}, texts.DAY_PROGRESS)
            else:
                answer = reply(prompts.TASK_DAY_PROBLEM, {}, texts.DAY_PROBLEM)
            parts = [answer, *details]
            if days.closing:
                parts.append(days.closing)
            return turn("\n".join(parts), None, days.suggestions)
        if step is not None:
            reading.rejected.update(step.problems)
            task = step.task
            if not step.details:
                # A question or a remark only: this turn stored nothing.
                task += prompts.NOTHING_STORED
            parts = [reply(task, step.facts, step.draft), *step.details]
            if replanned:
                parts.append(texts.DAY_WAYS_REPLANNED)
            if step.closing:
                parts.append(step.closing)
            answer = turn("\n".join(parts), None)
            answer.choices = step.choices
            return answer

    # 4. Nothing new since the last search and the user is not giving trip
    #    data: answer without searching again.
    if text and searched_before and not changed and reading.intent != "trip_info":
        draft = texts.nothing_changed(search_request)
        facts = {"current_search": search_request}
        return turn(reply(prompts.TASK_TALK, facts, draft), None)

    # 5. Search. The results are new, so an earlier choice no longer applies.
    try:
        answer = planner.plan(search_request)
    except PlannerUnavailable:
        return Turn(texts.PLANNER_UNAVAILABLE, _result("error"), reading.rejected)
    if answer["status"] == "error":
        return Turn(texts.SEARCH_FAILED, _result("error"), reading.rejected)
    choose = ""
    if itinerary is not None:
        itinerary.clear_routes()
        choose = "\n" + texts.DOOR_QUESTIONS[door_to_door.SELECTED]

    use_optimizer = settings.OPTIMIZATION_AGENT_ENABLED
    if answer["status"] == "ok":
        review = optimizer.review(answer["journeys"]) if use_optimizer else {}
        facts = {"search": search_request, "connections_found": len(answer["journeys"])}
        intro = reply(
            prompts.TASK_RESULTS, facts, texts.results_intro(search_request, answer["journeys"])
        )
        # Prices and times in the list never pass through the LLM: the code appends it.
        listing = texts.journey_list(answer["journeys"], review)
        result = _result("ok", journeys=answer["journeys"], review=review)
        return turn(f"{intro}\n{listing}{choose}", result)

    details = answer["no_results"]
    draft = texts.no_results(search_request, details)
    closest = details["closest_journey"]
    facts = {
        "search": search_request,
        "reason": details["reason"],
        "direction": details.get("direction"),
        "closest_outside_criteria": closest
        and {"price": texts.total_price(closest), "stops": closest["stops"]},
        "alternative": None,
    }
    alternative = None
    if use_optimizer:
        alternative = optimizer.find_alternative(
            search_request, details, llm=llm, planner=planner, today=today
        )
    listing = ""
    if alternative:
        draft += " " + alternative["description"]
        relaxed = alternative["request"]
        facts["alternative"] = {
            "change": alternative["strategy"],
            "departure": relaxed["departure"],
            "return": relaxed["return"],
            "max_stops": relaxed["max_stops"],
            "connections_found": len(alternative["journeys"]),
        }
        listing = "\n" + texts.journey_list(alternative["journeys"], alternative["review"]) + choose
    result = _result("no_results", no_results=details, alternative=alternative)
    return turn(reply(prompts.TASK_NO_RESULTS, facts, draft) + listing, result)


def _led_by_llm(
    *, llm, toolbox, state, itinerary, history, text, suggestions, step, days, blocks, rejected,
    tab_day, talked, asked_before=None,
) -> dict | None:
    """One reply written by the LLM around the facts of the code; None if that failed.

    Returns {"reply", "suggestions"} and notes in the itinerary what the reply
    asked for, so the next message can be read against it.
    """
    done = [*((step.facts.get("stored_or_planned") or []) if step is not None else []),
            *(days.done if days is not None else [])]
    # What the code needs to know next, if anything: the LLM must ask exactly that.
    must_ask, closing_draft = None, ""
    if itinerary.awaiting_time:
        must_ask = {"topic": "time", "what": f"At what time the user wants to be at {itinerary.awaiting_time['title']!r}."}
        closing_draft = texts.day_ask_time(itinerary.awaiting_time["title"])
    elif itinerary.awaiting_pick:
        name = itinerary.awaiting_pick["place"]["name"]
        must_ask = {"topic": "day", "what": f"On which day of the stay the user wants to visit {name!r}."}
        closing_draft = texts.day_ask_day(name)
    try:
        talk = conversation.run(
            llm=llm, toolbox=toolbox or McpToolBox(), state=state, itinerary=itinerary, history=history,
            text=text, suggestions=suggestions, done=done, not_used=dict(rejected), blocks=blocks,
            must_ask=must_ask, tab_day=tab_day, talk_day=talked,
            intro_draft=texts.PROGRESS if blocks else texts.TALK_DRAFT,
            closing_draft=closing_draft,
        )
    except (LLMError, ToolError) as error:
        logger.warning("The LLM could not lead this turn, the fixed texts are used: %s", type(error).__name__)
        return None
    parts = [talk.intro, *blocks]
    if talk.listing:
        parts.append(talk.listing)
    if talk.closing:
        if (blocks or talk.listing) and talk.asked in conversation.HEADINGS and talk.asked != asked_before:
            # A small heading sets the next part of the trip apart from the facts above it.
            # Not again while the conversation stays with the same part.
            parts.append(texts.heading(conversation.HEADINGS[talk.asked]))
        parts.append(talk.closing)
    itinerary.asked_topic = talk.asked
    about = set(days.dates if days is not None else [])
    if talk.suggestions and talk.suggestions.get("date"):
        about.add(talk.suggestions["date"])
    if len(about) == 1:
        itinerary.talk_day = about.pop()
    return {"reply": "\n".join(parts), "suggestions": talk.suggestions}


def _pending(
    itinerary, journeys, suggestions_fresh: bool, awaiting: dict | None = None,
    awaiting_pick: dict | None = None, asked_topic: str | None = None, leading: bool = False,
) -> str | None:
    """The open question after the search, so a bare answer can be read against it."""
    if itinerary is None:
        return None
    # The last reply asked at what time the user wants to be somewhere.
    if awaiting is not None:
        return "plan_time"
    # … or on which day a picked place should go.
    if awaiting_pick is not None:
        return "plan_date"
    if leading:
        # The LLM asked the last question itself and said what it was about.
        return conversation.ASK_FIELDS.get(asked_topic) or ("picked_place" if suggestions_fresh else None)
    pending = door_to_door.pending(itinerary, journeys)
    # A list of places was just shown: a bare number picks from it.
    if suggestions_fresh and pending != door_to_door.SELECTED:
        return "picked_place"
    return pending


def read_message(
    state: TripState,
    text: str,
    *,
    history: list[Message],
    llm,
    today: datetime.date,
    catalog: "places.Catalog | None" = None,
    pending: str | None = None,
    entries: list[dict] | tuple = (),
    focus_date: str | None = None,
    stay: tuple | None = None,
) -> Reading:
    """AG05: let the LLM read the message, then validate every value in code."""
    missing = state.missing_required_fields()
    assumed_before = [name for name in REQUIRED_FIELDS if state.provenance(name) == INFERRED]
    # `pending` is the open door-to-door question, if no trip data is asked for.
    asked = missing[0] if missing else ("confirmation" if assumed_before else pending)
    data = llm.structured(
        [*history[-HISTORY_LENGTH:], Message("user", text)],
        schema=prompts.EXTRACTION_SCHEMA,
        system=prompts.extraction_system(
            today=today, state=state.to_dict(), asked=asked, awaiting=assumed_before,
            entries=entries, focus_date=focus_date, stay=stay,
        ),
    )
    changes = _changes(data)
    before = state.to_dict()
    # The LLM names the parts it only assumed; map them to trip-state fields.
    assumed = {_PARTS.get(name, name) for name in _names(data.get("inferred"))}
    # One call for everything the message says, so that values of the same
    # message are checked against each other and not against outdated ones.
    # Places are matched against the planner's list: "lisbon" becomes
    # "Lissabon", a place without flights is rejected with the reason.
    checked = dict(changes)
    unknown_places = catalog.check(checked) if catalog else {}
    rejected = state.apply(checked, inferred=assumed, today=today)
    rejected.update(unknown_places)

    # A "yes" confirms assumed values; values changed in this message are not affected.
    confirmed = {name for name in _names(data.get("confirmed")) if name not in changes}
    # The agent asks only once: if it named its assumption last time and the user
    # carries on with other trip data without correcting it, the assumption stands.
    if asked == "confirmation" and changes:
        confirmed |= {name for name in assumed_before if name not in changes}
    state.confirm(confirmed)

    intent = data.get("intent")
    note = data.get("note")
    note = note.strip() if isinstance(note, str) and note.strip() else None
    # Older values that the new statement replaced: the reply should mention
    # that they are open again, so the user is not surprised by the question.
    for name in REQUIRED_FIELDS:
        if before[name]["value"] is not None and state.value(name) is None and name not in changes:
            if not (name == "return" and state.is_one_way()):
                reopened = (
                    f"Die bisherige Angabe „{texts.FIELD_LABELS[name]}“ passt nicht mehr zur "
                    "neuen Aussage und ist wieder offen."
                )
                note = f"{note} {reopened}" if note else reopened

    return Reading(
        rejected=rejected,
        intent=intent if intent in ("trip_info", "question", "smalltalk", "other") else "other",
        note=note,
        changes=changes,
        extras={**door_to_door.extras(data), **day_plan.extras(data)},
        dropped=[
            name
            for name, value in changes.items()
            if name not in rejected and not _took_effect(state, name, checked.get(name, value))
        ],
    )


def _took_effect(state: TripState, name: str, value) -> bool:
    """Whether a value the LLM returned is reflected in the state."""
    current = state.value(name)
    if value is None:
        return current is None
    if current is None:
        # The LLM gave a value, but the field is empty and nothing was rejected.
        return False
    if name == "trip_type":
        # "one way" plus a return date in one message: the date wins.
        return current == value or (value == ONE_WAY and state.value("return") is not None)
    return True


def _names(value) -> set[str]:
    return {item for item in value if isinstance(item, str)} if isinstance(value, list) else set()


def _window(data: dict, prefix: str) -> dict | None:
    earliest, latest = data.get(f"{prefix}_earliest"), data.get(f"{prefix}_latest")
    if earliest is None and latest is None:
        return None
    return {
        "earliest": earliest if earliest is not None else latest,
        "latest": latest if latest is not None else earliest,
    }


def _changes(data: dict) -> dict:
    """Turn the flat LLM answer into trip-state values; null means "not mentioned"."""
    changes = {
        name: data[name]
        for name in ("origin", "destination", "travelers", "max_stops")
        if data.get(name) is not None
    }
    for name in ("departure", "return"):
        window = _window(data, name)
        if window is not None:
            changes[name] = window
    if data.get("budget_amount") is not None:
        changes["budget"] = {
            "amount": data["budget_amount"],
            "currency": "EUR",
            "basis": data.get("budget_basis") or "per_person",
        }
    if isinstance(data.get("one_way"), bool):
        changes["trip_type"] = ONE_WAY if data["one_way"] else ROUND_TRIP
    # "Budget doesn't matter": take the value back, unless the same message sets it.
    for name in _names(data.get("cleared")):
        if name in CLEARABLE and name not in changes:
            changes[name] = None
    return changes


def build_search_request(state: TripState) -> dict:
    """AG04: the complete trip state as a search request for the Journey Planner."""
    assert state.is_complete(), "search needs " + ", ".join(REQUIRED_FIELDS)
    return {
        "origin": state.value("origin"),
        "destination": state.value("destination"),
        "departure": state.value("departure"),
        "return": None if state.is_one_way() else state.value("return"),
        "travelers": state.value("travelers"),
        "max_price": state.value("budget"),
        "max_stops": state.value("max_stops"),
        "modes": ["flight"],
    }


def _result(status, *, journeys=(), review=None, no_results=None, alternative=None) -> dict:
    return {
        "status": status,
        "journeys": list(journeys),
        "review": review or {},
        "no_results": no_results,
        "alternative": alternative,
    }
