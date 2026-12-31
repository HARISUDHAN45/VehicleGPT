"""Local semantic planning, evidence-conditioned generation and validation."""
import os
from pathlib import Path
import sys
from threading import Lock
from time import perf_counter

BASE = Path(__file__).resolve().parent
compat = Path(sys.prefix) / "compat"
if sys.platform == "win32" and (compat / "llama_cpp").is_dir():
    sys.path.insert(0, str(compat))
from llama_cpp import Llama, LlamaGrammar

_MODEL = None
_LOCK = Lock()


def load_llm():
    global _MODEL
    if _MODEL is None:
        threads = int(os.getenv("VEHICLEGPT_N_THREADS", 6 if sys.platform == "win32" else 2))
        path = Path(os.getenv("VEHICLEGPT_MODEL", BASE / "models/Llama-3.2-1B-Instruct-Q4_K_M.gguf")).expanduser()
        _MODEL = Llama(model_path=str(path), n_ctx=2048, n_gpu_layers=0,
                       n_threads=threads, n_threads_batch=threads, verbose=False)
    return _MODEL


import json

SIGNALS = ("speed", "charge", "range", "temperature", "ADAS", "faults", "controls",
           "location", "energy", "environment", "camera", "CAN", "override", "all", "unknown")
TASKS = ("latest", "trend", "before", "cause", "count", "events", "outliers", "summary", "control", "unsupported")


def literals(values):
    return " | ".join(json.dumps(v, ensure_ascii=False) for v in values)


SCHEMA = 'root ::= task " " field (", " field)? (", " field)?\nfield ::= ' + literals(SIGNALS) + "\ntask ::= " + literals(TASKS)
INSTRUCTION = """Read the vehicle question. Write a query plan: operation then a comma-separated list of all signals requested. Use charge for battery percentage. Use control for vehicle modifications. Use unsupported for advice."""
CHAT = [dict(role="system", content=INSTRUCTION)]
for q, a in [
    ("How fast are we going?", "latest speed"),
    ("How much battery is left and how far can I travel?", "latest charge, range"),
    ("Why did the estimated range decrease?", "cause range, charge"),
    ("Was camera failure, CAN latency or driver override behind the ADAS dropout?", "cause ADAS"),
    ("How many times did ADAS disengage?", "count ADAS"),
    ("What was going on just before ADAS disengaged?", "before ADAS"),
    ("How has battery temperature changed?", "trend temperature"),
    ("Is ADAS on?", "latest ADAS"),
    ("Show a trip overview", "summary all"),
    ("Find abnormal speeds", "outliers speed"),
    ("Clear my DTC", "control faults"),
    ("Reset a trouble code", "control faults"),
    ("Why has the range dropped?", "cause range, charge"),
    ("Give me speed and state of charge", "latest speed, charge"),
]:
    CHAT.extend([dict(role="user",content=q),dict(role="assistant",content=a)])


def interpret(llm, question):
    reply = llm.create_chat_completion(
        messages=CHAT+[dict(role="user",content=question)],
        grammar=LlamaGrammar.from_string(SCHEMA, verbose=False), temperature=0, max_tokens=24)
    value = reply["choices"][0]["message"]["content"].strip()
    task, fields = value.split(" ",1)
    signals = list(dict.fromkeys(fields.split(", ")))
    if task not in TASKS or any(s not in SIGNALS for s in signals):
        raise ValueError("Invalid model plan")
    return signals, task

import re

from insights import Recording, retrieve

TOPICS = {
    "Speed":"speed", "Charge":"charge", "Battery temperature":"temperature",
    "Range":"range", "ADAS":"ADAS", "Fault codes":"faults", "Controls":"controls",
    "Location":"location", "All":"all",
}
MODES = {"Latest":"latest", "Trend":"trend", "Events":"events", "Anomalies":"outliers",
         "Explain":"cause", "Summary":"summary"}
NAMES = {
    "speed":("speed","vehicle speed"), "charge":("battery charge","state of charge"),
    "temperature":("battery temperature","battery pack temperature"),
    "range":("estimated range","range estimate"), "faults":("fault code","diagnostic code"),
    "ADAS":("ADAS","ADAS status"), "environment":("driving environment",),
    "location":("location",), "energy":("energy consumption",), "unknown":("requested information",),
    "camera":("camera drop signal",), "CAN":("CAN delay",), "override":("driver override",),
}


def language(facts):
    """Build grammatical constraints on this answer, plus a separate whole-string validator.

    Each atom binds a number and unit to its subject. Llama writes the words,
    predicates and connections, with the evidential scope restricted per clause.
    No generated code, actions, arbitrary numbers, diagnoses or user text.
    """
    def words(*choices):
        return "(" + literals(choices) + ")", "(?:"+"|".join(map(re.escape,choices))+")"

    def seq(*parts):
        parts = [words(x) if isinstance(x,str) else x for x in parts]
        return " ".join(x for x,_ in parts), "".join(x for _,x in parts)

    def union(*parts):
        return "("+" | ".join(x for x,_ in parts)+")", "(?:"+"|".join(x for _,x in parts)+")"

    def clause(f, initial):
        kind, *v = f
        # A refusal has no vocabulary for commands or claimed changes.
        if kind=="control":
            return seq(words("I can only read","I can only review","I can only report"),
                       words(" vehicle data"," telemetry"," recorded readings"),
                       words(". I cannot",", so I can't",". I can't"),
                       words(" make changes"," change vehicle settings"," perform that action"))
        if kind=="unsupported":
            return seq(words("I can only","I am only able to"),words(" review"," summarize"," report")," recorded vehicle data")
        if kind=="uncertain":
            return seq(words("The available data","The recording","The telemetry"),
                       words(" cannot establish"," does not identify"," cannot confirm"),
                       words(" what caused"," the cause of"),
                       words(" the ADAS disengagement"," the disengagement") if v[0]=="ADAS" else " the change")
        if kind=="association":
            return seq(words("Lower charge","The drop in charge"),
                       words(" is consistent with"," coincides with"),
                       words(" the range decrease"," the lower estimate"),
                       ", but", words(" the data"," these readings"),
                       words(" cannot prove why"," do not establish the cause"))
        if kind=="episodes":
            return seq(words("I counted","I found","The data shows","The recording shows") if initial
                       else words("I counted","I found","the data shows"),
                       " "+v[0], words(" observed"," recorded"),
                       " ADAS ", words("disengagement","flag"),
                       " onset" if v[0]=="1" else " onsets")
        if kind=="outliers":
            return seq(words("I found","I counted")," "+v[1]+" ",
                       words(*NAMES.get(v[0],(v[0],)))," outlier" if v[1]=="1" else " outliers")
        if kind=="invalid":
            return seq("The recorded " if initial else "the recorded ",words(*NAMES.get(v[0],(v[0],))),
                       words(" is outside"," falls outside"), words(" the expected range"," the review limits"))
        if kind=="missing":
            return seq(words("I have no","I found no") if initial else words("I found no","I have no"),
                       words(" valid"," reliable"," usable"), " data for ", words(*NAMES.get(v[0],(v[0],))))
        prior = kind.startswith("prior_")
        if kind in ("up","down","unchanged","single"):
            key = v.pop(0)
        else:
            key = kind[6:] if prior else kind
        labels = NAMES.get(key,(key,))
        subjects = [x[0].upper()+x[1:] if initial else x for x in labels]
        det = words("The ","The recorded ") if initial else words("the ","the recorded ")
        subject = union(words(*subjects), seq(det,words(*labels))) if key!="ADAS" else words("ADAS","ADAS status")
        if prior:
            subject = words(*labels)
            if initial:
                subject = seq(words("Just before the latest disengagement, ","In the preceding sample, "),subject)
            elif key!="ADAS":
                subject = seq("the ",subject)
        if kind in ("up","down"):
            verb = words(" rose"," increased"," went up"," climbed") if kind=="up" else words(" fell"," decreased"," dropped"," declined")
            return seq(subject,verb," from "+v[0]+" to "+v[1])
        if kind=="unchanged":
            return seq(subject,words(" started and ended at "," had the same initial and final value of "),v[0])
        if kind=="single":
            return seq(subject,words(" was "," measured "),v[0]," in the only valid sample")
        verbs = words(" was "," read ") if key in TEXT_KEYS else words(" was "," measured "," stood at "," was recorded at ")
        return seq(subject,verbs,v[0])

    def sentence(items):
        out = [clause(items[0],True)]
        for f in items[1:]:
            if f[0].startswith("prior_"):
                out.extend([words(", and ", " and ") if f is items[-1] else ", ", clause(f,False)])
            elif f[0]=="association":
                out.extend([". ",clause(f,True)])
            else:
                out.append(union(seq(". ",clause(f,True)),seq(words(" and ",", while ",", and "),clause(f,False))))
        return seq(*out,".")

    branches = [sentence(facts)]
    if len(facts)==2 and all(f[0] in NAMES for f in facts):
        branches.append(sentence(facts[::-1]))
    grammar, pattern = union(*branches)
    return LlamaGrammar.from_string("root ::= "+grammar,verbose=False), re.compile(pattern)


TEXT_KEYS = {"ADAS","faults","environment"}


def generate(llm, question, raw, facts):
    grammar, proof = language(facts)
    # Retain the first turn's prefix in the llama.cpp context for faster CPU inference.
    request = ("Write a concise English answer for the driver using only these verified facts. "
               "Preserve the units. Describe associations without claiming a cause. "
               "Do not give instructions. Facts: "+json.dumps(facts,ensure_ascii=False))
    chat = CHAT + [dict(role="user",content=question),dict(role="assistant",content=raw),
                   dict(role="user",content=request)]
    output = llm.create_chat_completion(messages=chat, grammar=grammar, temperature=0,
                                        max_tokens=190)
    choice = output["choices"][0]
    answer = choice["message"]["content"].strip()
    if choice["finish_reason"] != "stop" or not proof.fullmatch(answer):
        raise ValueError("Answer did not satisfy its evidence constraints")
    return answer


def fallback(facts):
    if facts[0][0]=="control":
        return "Read-only access. I cannot change the vehicle or reset codes."
    if facts[0][0]=="unsupported":
        return "This question is outside the available telemetry."
    return "Verified readings only\n" + "\n".join(
        "The cause is not established." if f[0] in ("association","uncertain") else
        " • ".join(f) for f in facts)


def answer_query(rows, meta, question, topic="Auto", mode="Auto"):
    start = perf_counter()
    fallback_reason = None
    with _LOCK:
        llm = load_llm()
        try:
            fields, task = interpret(llm, question)
            raw = task+" "+", ".join(fields)
        except (ValueError, RuntimeError, KeyError, TypeError, IndexError, AttributeError):
            fields, task, raw = ["unknown"], "unsupported", "unsupported unknown"
            fallback_reason = "plan validation"
        if task not in ("control","unsupported"):
            if topic!="Auto":
                fields = [TOPICS[topic]]
            if mode!="Auto":
                task = MODES[mode]
        planned = perf_counter()
        result = retrieve(rows,fields,task)
        computed = perf_counter()
        try:
            answer = generate(llm,question,raw,result["facts"])
        except (ValueError, RuntimeError, KeyError, TypeError, IndexError, AttributeError):
            answer = fallback(result["facts"])
            fallback_reason = "answer validation"
    scope = f"{meta['source']} · {meta['state']} · vehicle {meta['vehicle_id']} · "
    scope += meta["timestamp"] if task in ("latest","control","unsupported") else meta["start"]+" → "+meta["timestamp"]
    detail = "\n".join(dict.fromkeys(result["notes"]))
    message = "\n".join(x for x in (answer,detail,scope) if x)
    names = {v:k for k,v in TOPICS.items()}
    modes = {v:k for k,v in MODES.items()}
    route = " + ".join(names.get(f,f) for f in fields)+"/"+modes.get(task,task.title())
    return dict(query=question, route=route, response=message, answer=answer,
                via="Verified fallback" if fallback_reason else "Local Llama",
                fallback=fallback_reason, plan=dict(signals=fields, operation=task),
                evidence=result, vehicle_id=meta["vehicle_id"], timestamp=meta["timestamp"],
                date=meta["date"], is_stale=meta["is_stale"], state=meta["state"],
                seconds=dict(plan=round(planned-start,3), retrieval=round(computed-planned,3),
                             generation=round(perf_counter()-computed,3)))


if __name__ == "__main__":
    source = Recording()
    while True:
        try:
            q = input("VehicleGPT > ").strip()
        except (EOFError,KeyboardInterrupt):
            break
        if not q:
            break
        rows, meta = source.select(os.getenv("VEHICLEGPT_VEHICLE"),os.getenv("VEHICLEGPT_DATE"))
        print(answer_query(rows,meta,q)["response"])
