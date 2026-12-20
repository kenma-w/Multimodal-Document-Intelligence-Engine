from decimal import Decimal, InvalidOperation, localcontext
import re

from backend.schemas import Calculation


NUMBER = re.compile(
    r"(?:(?<![\w.])|(?<=INR)|(?<=USD)|(?<=EUR)|(?<=GBP)|(?<=AUD)|(?<=CAD)|(?<=Rs\.))"
    r"\(?[-+]?\d[\d,]*(?:\.\d+)?(?:[eE][-+]?\d+)?\)?"
    r"(?:(?!\w|\.\d)|(?=lakhs?\b|crores?\b|millions?\b|billions?\b|thousands?\b))", re.I,
)
CURRENCIES = {"inr": "INR", "₹": "INR", "rs": "INR", "rupees": "INR",
              "usd": "USD", "eur": "EUR", "€": "EUR", "gbp": "GBP", "£": "GBP",
              "aud": "AUD", "cad": "CAD", "$": "$"}
SCALES = {"thousand": 1000, "thousands": 1000, "lakh": 100000, "lakhs": 100000,
          "crore": 10000000, "crores": 10000000, "million": 1000000,
          "millions": 1000000, "billion": 1000000000, "billions": 1000000000}
COUNTS = {"count", "counts", "item", "items", "unit", "units", "store", "stores", "people", "requests"}


class EvidenceError(ValueError):
    pass


def number(value: str) -> Decimal:
    value = value.strip().replace(",", "")
    if value.startswith("(") and value.endswith(")"):
        value = "-" + value[1:-1]
    if len(value) > 60:
        raise EvidenceError("Number is too large.")
    try:
        result = Decimal(value)
        if not result.is_finite() or abs(result.adjusted()) > 30:
            raise EvidenceError("Number is outside the supported range.")
        return result
    except InvalidOperation as exc:
        raise EvidenceError("Invalid numeric value.") from exc


def numbers(text: str) -> list[Decimal]:
    return [number(match[0]) for match in NUMBER.finditer(text)]


def unit_info(text: str) -> tuple[str, Decimal]:
    words = re.findall(r"[a-zA-Z]+|[%₹$€£]", text.casefold())
    currencies = {CURRENCIES[word] for word in words if word in CURRENCIES}
    if len(currencies) > 1:
        raise EvidenceError("The unit contains inconsistent currencies.")
    scale_values = {SCALES[word] for word in words if word in SCALES}
    if len(scale_values) > 1:
        raise EvidenceError("The unit contains inconsistent scales.")
    rest = [word for word in words if word not in CURRENCIES and word not in SCALES and word not in ("in", "per")]
    if any(word in ("%", "percent", "percentage") for word in rest):
        return "percent", Decimal("0.01")
    currency = next(iter(currencies), "")
    measure = " ".join(word for word in rest if word not in COUNTS)
    return " ".join(part for part in (currency, measure) if part), Decimal(next(iter(scale_values), 1))


def validate_unit(unit: str, context: str, heading: str = ""):
    requested, scale = unit_info(unit)
    currencies = {CURRENCIES[word] for word in re.findall(r"[a-zA-Z]+|[₹$€£]", context.casefold()) if word in CURRENCIES}
    if len(currencies) > 1:
        raise EvidenceError("The numeric context contains inconsistent currencies.")
    combined = context + " " + heading
    words = re.findall(r"[a-zA-Z]+|[%₹$€£]", combined.casefold())
    allowed = set(words)
    for word in re.findall(r"[a-zA-Z]+|[%₹$€£]", unit.casefold()):
        if word in ("in", "per"):
            continue
        if word in CURRENCIES:
            if CURRENCIES[word] not in {CURRENCIES[w] for w in allowed if w in CURRENCIES}:
                raise EvidenceError("Currency is not supported by the evidence.")
            if currencies and CURRENCIES[word] not in currencies:
                raise EvidenceError("Currency conflicts with the numeric context.")
        elif word in SCALES:
            if SCALES[word] not in {SCALES[w] for w in allowed if w in SCALES}:
                raise EvidenceError("Scale is not supported by the evidence.")
        elif word not in allowed and not (word == "%" and "percent" in allowed):
            raise EvidenceError("Unit is not supported by the evidence.")
    requested_currencies = {CURRENCIES[word] for word in re.findall(r"[a-zA-Z]+|[₹$€£]", unit.casefold()) if word in CURRENCIES}
    available_currencies = currencies or {CURRENCIES[word] for word in words if word in CURRENCIES}
    if available_currencies and not requested_currencies:
        raise EvidenceError("The currency was omitted.")
    local_scales = {SCALES[word] for word in re.findall(r"[a-zA-Z]+", context.casefold()) if word in SCALES}
    available_scales = local_scales or {SCALES[word] for word in words if word in SCALES}
    if len(available_scales) > 1 or (available_scales and scale not in available_scales):
        raise EvidenceError("The numeric scale was omitted or is inconsistent.")
    return requested, scale


def display(value: Decimal) -> str:
    with localcontext() as ctx:
        ctx.prec = 50
        text = format(value.quantize(Decimal("0.000001")), "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def calculate(plan: Calculation, validated: list[dict]) -> dict:
    values = {}
    for item in validated:
        if not re.fullmatch(r"o[1-9][0-9]*", item["id"]) or item["id"] in values:
            raise EvidenceError("Operand IDs must be unique o1, o2, and so on.")
        values[item["id"]] = item
    trace = []
    with localcontext() as ctx:
        ctx.prec = 34
        for index, step in enumerate(plan.steps, 1):
            if any(key not in values for key in step.inputs) or len(set(step.inputs)) != len(step.inputs):
                raise EvidenceError("A calculation references invalid or repeated operands.")
            args = [values[key] for key in step.inputs]
            op = step.operation
            if op in ("subtract", "divide", "percent", "percent_change", "compare") and len(args) != 2:
                raise EvidenceError("This operation requires two inputs.")
            same = len({item["dimension"] for item in args}) == 1
            if op in ("sum", "subtract", "average", "min", "max", "percent", "percent_change", "compare") and not same:
                raise EvidenceError("Calculation operands have incompatible units or currencies.")
            base = [item["value"] * item["scale"] for item in args]
            dimension, scale, unit = args[0]["dimension"], args[0]["scale"], args[0]["unit"]
            winners = []
            if op == "sum":
                result = sum(base)
            elif op == "subtract":
                result = base[0] - base[1]
            elif op == "average":
                result = sum(base) / len(base)
            elif op in ("min", "max"):
                result = min(base) if op == "min" else max(base)
                winners = [item["label"] for item, value in zip(args, base) if value == result]
            elif op == "multiply":
                dimensional = [item for item in args if item["dimension"] and item["dimension"] != "percent"]
                if len(dimensional) > 1:
                    raise EvidenceError("Multiplication of two dimensioned quantities is unsupported.")
                result = Decimal(1)
                for value in base:
                    result *= value
                chosen = dimensional[0] if dimensional else args[0]
                dimension, scale, unit = chosen["dimension"], chosen["scale"], chosen["unit"]
            elif op in ("divide", "percent", "percent_change"):
                denominator = base[0] if op == "percent_change" else base[1]
                if denominator == 0:
                    raise EvidenceError("Division by zero is undefined.")
                if op == "percent_change":
                    result = (base[1] - base[0]) / denominator
                else:
                    result = base[0] / denominator
                if op == "divide" and not same and args[1]["dimension"]:
                    raise EvidenceError("Division by an incompatible unit is unsupported.")
                if op != "divide":
                    dimension, scale, unit = "percent", Decimal("0.01"), "%"
                elif same:
                    dimension, scale, unit = "", Decimal(1), ""
            elif op == "compare":
                if index != len(plan.steps):
                    raise EvidenceError("A comparison must be the final step.")
                result = Decimal(1 if base[0] > base[1] else -1 if base[0] < base[1] else 0)
                dimension, scale, unit = "", Decimal(1), ""
            else:
                raise EvidenceError("Unsupported calculation operation.")
            value = result / scale
            if not value.is_finite() or abs(value.adjusted()) > 30:
                raise EvidenceError("Calculation is outside the supported numeric range.")
            label = ", ".join(winners) if winners else f"step {index}"
            used = set().union(*(item["used"] for item in args))
            values[f"s{index}"] = {"id": f"s{index}", "value": value, "scale": scale,
                "dimension": dimension, "unit": unit, "label": label, "used": used}
            trace.append({"id": f"s{index}", "operation": op, "inputs": step.inputs,
                "input_values": [display(item["value"]) for item in args],
                "input_units": [item["unit"] for item in args],
                "result": display(value), "unit": unit, "winners": winners})
    final = values[f"s{len(plan.steps)}"]
    if final["used"] != set(item["id"] for item in validated):
        raise EvidenceError("The plan includes unused operands.")
    last = plan.steps[-1]
    if last.operation == "compare":
        left, right = [values[key] for key in last.inputs]
        relation = "greater than" if final["value"] > 0 else "less than" if final["value"] < 0 else "equal to"
        answer = f"{left['label']} is {relation} {right['label']}."
    else:
        winner = ", ".join(trace[-1]["winners"])
        quantity = f"{display(final['value'])} {final['unit']}".strip()
        answer = f"{plan.label}: {winner + ', ' if winner else ''}{quantity}."
    approximate = any(item["approximate"] for item in validated)
    if approximate:
        answer = "Approximately: " + answer
    return {"answer": answer, "result": display(final["value"]), "unit": final["unit"],
            "steps": trace, "approximate": approximate, "decimal_places": 6}
