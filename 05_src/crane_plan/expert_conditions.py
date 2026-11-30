"""Russian presentation of conditional verification evidence for PPRk."""

from __future__ import annotations


def _code_description(code: str) -> str:
    if code.startswith("STAGE2_LOGISTICS_REQUIRED"):
        return (
            "Логистика этапа 2 требует подтверждения после выбора расчётного "
            "варианта и уточнения фактической организации строительной площадки."
        )
    return f"Условие независимой проверки: {code}."


def _reason_description(reason: str) -> str:
    if reason == "UNLOADING_SOURCE_MISSING":
        return (
            "Зона разгрузки или исходная точка подачи материалов не подтверждена "
            "для принятой схемы работы крана."
        )
    return f"Основание: {reason}." if reason else ""


def build_expert_conditions_text(
    *,
    verification_status: str,
    codes: tuple[str, ...],
    reasons: tuple[str, ...],
    messages: tuple[str, ...],
    app_version: str,
    engine_version: str,
    catalog_version: str,
    calculated_at: str,
    release_id: str,
    protocol_run_id: str,
    protocol_result_sha256: str,
) -> str:
    paragraphs = [
        "УСЛОВИЯ ЭКСПЕРТНОГО ПОДТВЕРЖДЕНИЯ",
        f"Статус независимой проверки: {verification_status}.",
    ]
    for index, code in enumerate(codes, 1):
        reason = reasons[index - 1] if index <= len(reasons) else ""
        detail = _code_description(code)
        reason_text = _reason_description(reason)
        paragraphs.append(
            f"Условие {index}. Код: {code}. {detail} {reason_text}".strip()
        )
    for message in messages:
        if str(message).strip():
            paragraphs.append(f"Сообщение проверки: {str(message).strip()}")
    paragraphs.extend((
        "Требуемое действие: после принятия варианта крана назначить или "
        "скорректировать зону разгрузки, проверить доступность подачи материалов "
        "для каждого крана и подтвердить маршруты этапа 2.",
        "Ответственный: специалист, назначенный разработчиком ППРк.",
        "Ф.И.О. специалиста: ______________________________",
        "Подпись: ____________________    Дата: ____________________",
        "Прослеживаемость выпуска: "
        f"КранПлан {app_version or 'Не заполнено'}; ядро {engine_version or 'Не заполнено'}; "
        f"каталог {catalog_version or 'Не заполнено'}; расчёт {calculated_at or 'Не заполнено'}; "
        f"идентификатор {release_id or 'Не заполнено'}; протокол {protocol_run_id or 'Не заполнено'}; "
        f"результат {protocol_result_sha256 or 'Не заполнено'}.",
    ))
    return "\n\n".join(paragraphs)

