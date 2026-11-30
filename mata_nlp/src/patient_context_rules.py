"""
ConText trigger rules written for patient language.

ConText (Harkema et al., 2009) is an algorithm plus a rule set. Its default
rules are clinical shorthand ("history of", "status post", "r/o") and do not
fire on patient wording such as "I had a fever last week". This table keeps
the algorithm and replaces the rules. local_context.py applies it.

Direction:
    FORWARD    the trigger comes BEFORE the symptom   "my mother has asthma"
    BACKWARD   the trigger comes AFTER the symptom    "a fever last week"
    TERMINATE  ends any scope that reaches it

Categories (ConText's own, plus DEPENDENT):
    HISTORICAL           the user's, but not now
    FAMILY               somebody else's
    DEPENDENT            somebody the user may be asking on behalf of
    POSSIBLE_EXISTENCE   mentioned, not asserted

Owner: Aljoury.
"""

# (literal, category, direction)
PATIENT_RULES = [
    # ---- HISTORICAL: it happened, but it is not happening now --------------
    ("last week", "HISTORICAL", "BACKWARD"),
    # "last week" does not match inside "last weekend", so it has its own rule.
    ("last weekend", "HISTORICAL", "BACKWARD"),
    ("over the weekend", "HISTORICAL", "BACKWARD"),
    # Seasons.
    ("last winter", "HISTORICAL", "BACKWARD"),
    ("last summer", "HISTORICAL", "BACKWARD"),
    ("last spring", "HISTORICAL", "BACKWARD"),
    ("last autumn", "HISTORICAL", "BACKWARD"),
    ("last fall", "HISTORICAL", "BACKWARD"),
    ("a couple of days ago", "HISTORICAL", "BACKWARD"),
    ("a couple days ago", "HISTORICAL", "BACKWARD"),
    ("the other day", "HISTORICAL", "BACKWARD"),
    ("last month", "HISTORICAL", "BACKWARD"),
    ("last year", "HISTORICAL", "BACKWARD"),
    ("last night", "HISTORICAL", "BACKWARD"),
    ("a few days ago", "HISTORICAL", "BACKWARD"),
    ("a week ago", "HISTORICAL", "BACKWARD"),
    ("a month ago", "HISTORICAL", "BACKWARD"),
    ("years ago", "HISTORICAL", "BACKWARD"),
    ("months ago", "HISTORICAL", "BACKWARD"),
    ("days ago", "HISTORICAL", "BACKWARD"),
    ("but it is gone now", "HISTORICAL", "BACKWARD"),
    ("they are gone now", "HISTORICAL", "BACKWARD"),
    ("but that is gone", "HISTORICAL", "BACKWARD"),
    ("cleared up now", "HISTORICAL", "BACKWARD"),
    ("that has gone", "HISTORICAL", "BACKWARD"),
    ("which went away", "HISTORICAL", "BACKWARD"),
    ("used to have", "HISTORICAL", "FORWARD"),
    ("i used to get", "HISTORICAL", "FORWARD"),
    ("in the past", "HISTORICAL", "FORWARD"),
    ("previously", "HISTORICAL", "FORWARD"),
    ("when i was younger", "HISTORICAL", "FORWARD"),
    ("as a child", "HISTORICAL", "FORWARD"),
    # Not a bare "i had": people open almost any complaint with it, including
    # current ones.
    ("i used to have", "HISTORICAL", "FORWARD"),
    ("i had it", "HISTORICAL", "FORWARD"),
    # A symptom the person says is over:
    #   "i had terrible migraines in high school but HAVE NOT HAD ONE IN YEARS"
    #   "a horrible sore throat TWO WEEKS AGO but its COMPLETELY CLEARED now"
    ("have not had one in", "HISTORICAL", "BACKWARD"),
    ("have not had them since", "HISTORICAL", "BACKWARD"),
    ("have not had one since", "HISTORICAL", "BACKWARD"),
    ("have not had it since", "HISTORICAL", "BACKWARD"),
    ("have not had any since", "HISTORICAL", "BACKWARD"),
    ("has not happened again", "HISTORICAL", "BACKWARD"),
    ("never happened again", "HISTORICAL", "BACKWARD"),
    ("weeks ago", "HISTORICAL", "BACKWARD"),
    ("completely cleared", "HISTORICAL", "BACKWARD"),
    ("cleared now", "HISTORICAL", "BACKWARD"),
    ("recovered fully", "HISTORICAL", "BACKWARD"),
    ("fully recovered", "HISTORICAL", "BACKWARD"),
    ("and it stopped", "HISTORICAL", "BACKWARD"),
    ("but it stopped", "HISTORICAL", "BACKWARD"),
    ("it has healed", "HISTORICAL", "BACKWARD"),
    ("its healed", "HISTORICAL", "BACKWARD"),
    # Day words: "stood up fast YESTERDAY everything spun". local_context.py
    # treats these as BIDIRECTIONAL, because a day word comes before the
    # symptom as often as after it. "since yesterday" stays ongoing (see
    # ONGOING_PREFIXES there).
    ("yesterday", "HISTORICAL", "BACKWARD"),
    # Informal spelling; the spell corrector does not touch context triggers.
    ("last nite", "HISTORICAL", "BACKWARD"),
    ("on monday", "HISTORICAL", "BACKWARD"),
    ("on tuesday", "HISTORICAL", "BACKWARD"),
    ("on wednesday", "HISTORICAL", "BACKWARD"),
    ("on thursday", "HISTORICAL", "BACKWARD"),
    ("on friday", "HISTORICAL", "BACKWARD"),
    ("on saturday", "HISTORICAL", "BACKWARD"),
    ("on sunday", "HISTORICAL", "BACKWARD"),
    # More ways of saying it has stopped.
    ("then stopped", "HISTORICAL", "BACKWARD"),
    ("then it stopped", "HISTORICAL", "BACKWARD"),
    ("no more since then", "HISTORICAL", "BACKWARD"),
    ("none since then", "HISTORICAL", "BACKWARD"),
    ("then fine today", "HISTORICAL", "BACKWARD"),
    # Bare "used to": "my hand used to go numb".
    ("used to", "HISTORICAL", "FORWARD"),

    # ---- DEPENDENT: the person being described may BE the patient ----------
    # A parent typing "my son has a fever" is usually asking about the son.
    # ConText would call this FAMILY and drop the symptom; DEPENDENT keeps it
    # so the app can ask who the assessment is for.
    ("my son", "DEPENDENT", "FORWARD"),
    ("my daughter", "DEPENDENT", "FORWARD"),
    ("my child", "DEPENDENT", "FORWARD"),
    ("my kid", "DEPENDENT", "FORWARD"),
    ("my baby", "DEPENDENT", "FORWARD"),
    ("my toddler", "DEPENDENT", "FORWARD"),
    ("my newborn", "DEPENDENT", "FORWARD"),

    # ---- FAMILY: the symptom belongs to someone else -----------------------
    ("my mother", "FAMILY", "FORWARD"),
    ("my mum", "FAMILY", "FORWARD"),
    ("my mom", "FAMILY", "FORWARD"),
    ("my father", "FAMILY", "FORWARD"),
    ("my dad", "FAMILY", "FORWARD"),
    ("my sister", "FAMILY", "FORWARD"),
    ("my brother", "FAMILY", "FORWARD"),
    ("my wife", "FAMILY", "FORWARD"),
    ("my husband", "FAMILY", "FORWARD"),
    ("my friend", "FAMILY", "FORWARD"),
    ("my grandmother", "FAMILY", "FORWARD"),
    ("my granddad", "FAMILY", "FORWARD"),
    ("my grandad", "FAMILY", "FORWARD"),
    ("my grandpa", "FAMILY", "FORWARD"),
    ("my grandma", "FAMILY", "FORWARD"),
    ("my nan", "FAMILY", "FORWARD"),
    ("my grandfather", "FAMILY", "FORWARD"),
    # More relatives. Adults are FAMILY; children are DEPENDENT.
    ("my partner", "FAMILY", "FORWARD"),
    ("my boyfriend", "FAMILY", "FORWARD"),
    ("my girlfriend", "FAMILY", "FORWARD"),
    ("my aunt", "FAMILY", "FORWARD"),
    ("my uncle", "FAMILY", "FORWARD"),
    ("my cousin", "FAMILY", "FORWARD"),
    ("my niece", "FAMILY", "FORWARD"),
    ("my nephew", "FAMILY", "FORWARD"),
    ("my parents", "FAMILY", "FORWARD"),
    ("my sibling", "FAMILY", "FORWARD"),
    ("my girl", "DEPENDENT", "FORWARD"),
    ("my boy", "DEPENDENT", "FORWARD"),
    ("my little one", "DEPENDENT", "FORWARD"),
    ("my grandson", "DEPENDENT", "FORWARD"),
    ("my granddaughter", "DEPENDENT", "FORWARD"),
    ("runs in my family", "FAMILY", "BACKWARD"),
    ("in my family", "FAMILY", "BACKWARD"),
    ("family history of", "FAMILY", "FORWARD"),
    # Explicit and unambiguous: whatever was just described is not theirs.
    ("not me", "FAMILY", "BACKWARD"),
    ("not mine", "FAMILY", "BACKWARD"),

    # ---- POSSIBLE: raised as a worry, not asserted -------------------------
    ("i was worried it was", "POSSIBLE_EXISTENCE", "FORWARD"),
    ("i am worried it is", "POSSIBLE_EXISTENCE", "FORWARD"),
    ("worried it might be", "POSSIBLE_EXISTENCE", "FORWARD"),
    ("i thought it was", "POSSIBLE_EXISTENCE", "FORWARD"),
    # "I thought I had a swollen eyelid". If a retraction follows ("...but
    # actually I don't") the denial wins, because denial is tested first.
    ("i thought i had", "POSSIBLE_EXISTENCE", "FORWARD"),
    ("i think it might be", "POSSIBLE_EXISTENCE", "FORWARD"),
    ("i wonder if it is", "POSSIBLE_EXISTENCE", "FORWARD"),
    ("wondering if i have", "POSSIBLE_EXISTENCE", "FORWARD"),
    # General forms of the two above: "wondering if it could be vertigo".
    ("wondering if", "POSSIBLE_EXISTENCE", "FORWARD"),
    ("i wonder if", "POSSIBLE_EXISTENCE", "FORWARD"),
    ("could it be", "POSSIBLE_EXISTENCE", "FORWARD"),
    ("might be", "POSSIBLE_EXISTENCE", "FORWARD"),
    ("maybe", "POSSIBLE_EXISTENCE", "FORWARD"),
    ("not sure if it is", "POSSIBLE_EXISTENCE", "FORWARD"),
    ("is this", "POSSIBLE_EXISTENCE", "FORWARD"),
    ("do i have", "POSSIBLE_EXISTENCE", "FORWARD"),
    # The person is weighing a symptom: "i think im short of breath?".
    # Wordings with a negator ("not sure if", "cant tell if") are
    # HEDGED_NEGATORS in normalize.py instead.
    ("i think i am", "POSSIBLE_EXISTENCE", "FORWARD"),
    ("i think i have", "POSSIBLE_EXISTENCE", "FORWARD"),
    ("i might have", "POSSIBLE_EXISTENCE", "FORWARD"),
    ("i may have", "POSSIBLE_EXISTENCE", "FORWARD"),
    ("it could be", "POSSIBLE_EXISTENCE", "FORWARD"),

    # ---- HYPOTHETICAL: a risk described, not a symptom reported ------------
    # A warning the user was given, not a symptom they have: "it CAN CAUSE
    # stomach pain if taken too long". Marked uncertain, so it is asked
    # about rather than counted.
    ("can cause", "POSSIBLE_EXISTENCE", "FORWARD"),
    ("could cause", "POSSIBLE_EXISTENCE", "FORWARD"),
    ("may cause", "POSSIBLE_EXISTENCE", "FORWARD"),
    ("might cause", "POSSIBLE_EXISTENCE", "FORWARD"),
    ("can lead to", "POSSIBLE_EXISTENCE", "FORWARD"),
    ("may lead to", "POSSIBLE_EXISTENCE", "FORWARD"),
    ("known to cause", "POSSIBLE_EXISTENCE", "FORWARD"),
    ("side effects include", "POSSIBLE_EXISTENCE", "FORWARD"),
    ("side effects are", "POSSIBLE_EXISTENCE", "FORWARD"),
    ("warned me about", "POSSIBLE_EXISTENCE", "FORWARD"),
    ("told me to watch for", "POSSIBLE_EXISTENCE", "FORWARD"),
    ("watch out for", "POSSIBLE_EXISTENCE", "FORWARD"),
    ("risk of", "POSSIBLE_EXISTENCE", "FORWARD"),
    ("in case of", "POSSIBLE_EXISTENCE", "FORWARD"),

    # ---- COUNTERFACTUAL: something they did NOT have ----------------------
    # "I would rather have had A MIGRAINE than the pain I suffered": the
    # migraine never happened, the pain did, so "than" ends the scope.
    ("would rather have had", "POSSIBLE_EXISTENCE", "FORWARD"),
    ("would rather have", "POSSIBLE_EXISTENCE", "FORWARD"),
    ("would have preferred", "POSSIBLE_EXISTENCE", "FORWARD"),
    ("i would take", "POSSIBLE_EXISTENCE", "FORWARD"),
    ("better than having", "POSSIBLE_EXISTENCE", "FORWARD"),
    ("than", "TERMINATE", "TERMINATE"),

    # ---- TERMINATE: where a modifier's reach stops -------------------------
    # Patients separate one complaint from the next with these, so a
    # HISTORICAL scope does not run on into a current symptom.
    ("but now", "TERMINATE", "TERMINATE"),
    ("the only thing", "TERMINATE", "TERMINATE"),
    ("what is bothering me", "TERMINATE", "TERMINATE"),
    ("bothering me is", "TERMINATE", "TERMINATE"),
    ("right now i have", "TERMINATE", "TERMINATE"),
    ("currently", "TERMINATE", "TERMINATE"),
    ("now just", "TERMINATE", "TERMINATE"),
    ("but it is just", "TERMINATE", "TERMINATE"),
    ("whereas", "TERMINATE", "TERMINATE"),
]


def build(ConTextRule):
    """
    Turn the table above into medspaCy ConTextRule objects.

    Used only by the optional medspaCy comparison in context_assess.py. The
    class is passed in so this module has no dependencies.
    """
    out = []
    for literal, category, direction in PATIENT_RULES:
        try:
            out.append(ConTextRule(literal, category, direction=direction))
        except TypeError:
            # Older medspaCy used `rule=` rather than `direction=`.
            out.append(ConTextRule(literal, category, rule=direction))
    return out

