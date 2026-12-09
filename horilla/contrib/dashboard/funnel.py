"""Flow-based stage funnel for dashboards and reports: the leads and deals charts and funnel components."""


def stage_reach_counts(queryset, stage_field, value_field=None, include_lost=False):
    """
    Flow-based funnel: how many records REACHED each stage, not how many sit
    there now.

    A record counts toward a stage when its current stage, or any stage it was
    moved to according to the audit log, is at that stage's order or later.
    Closed won/lost stages (``stage_type``) count only records currently in
    them, since a lost deal never passed through the won stage.

    Lost stages are an exit, not a funnel step, so they are left out unless
    ``include_lost`` is set.

    Returns ``[{"name", "order", "count", "total", "ids"}]`` in stage order;
    stages with the same name across companies are merged.
    """
    import json

    from auditlog.models import LogEntry
    from django.contrib.contenttypes.models import ContentType

    model = queryset.model
    stage_model = model._meta.get_field(stage_field).related_model
    stages = {s.pk: s for s in stage_model.objects.all()}

    def kind(stage):
        return stage.stage_type

    columns = ["pk", f"{stage_field}_id"] + ([value_field] if value_field else [])
    records = list(queryset.values_list(*columns))
    pks = [str(r[0]) for r in records]

    first_order = {}
    for st in stages.values():
        if kind(st) == "open":
            c = st.company_id
            first_order[c] = min(first_order.get(c, st.order), st.order)

    reached_max = {}  # pk -> highest stage order ever held
    ctype = ContentType.objects.get_for_model(model)
    for i in range(0, len(pks), 500):
        entries = LogEntry.objects.filter(
            content_type=ctype,
            object_pk__in=pks[i : i + 500],
            action=LogEntry.Action.UPDATE,
        ).values_list("object_pk", "changes")
        for object_pk, changes in entries:
            try:
                changes = json.loads(changes) if isinstance(changes, str) else changes
                new_id = int(changes[stage_field][1])
            except (KeyError, IndexError, TypeError, ValueError):
                continue
            stage = stages.get(new_id)
            if stage is not None and kind(stage) == "open":
                key = int(object_pk)
                reached_max[key] = max(reached_max.get(key, 0), stage.order)

    buckets = {}
    for stage in stages.values():
        bucket = buckets.setdefault(
            stage.name,
            {
                "name": stage.name,
                "order": stage.order,
                "count": 0,
                "total": 0,
                "ids": set(),
            },
        )
        bucket["order"] = min(bucket["order"], stage.order)
        bucket["ids"].add(stage.pk)

    for record in records:
        pk, current_id = record[0], record[1]
        current = stages.get(current_id)
        if current is None:
            continue
        value = (record[2] or 0) if value_field else 0
        current_type = kind(current)
        if current_type == "open":
            top = max(reached_max.get(pk, 0), current.order)
        elif current_type == "won":
            top = float("inf")  # a won deal passed through every open stage
        else:
            # lost: what the log shows, and at least the first stage (every
            # record starts there)
            top = max(reached_max.get(pk, 0), first_order.get(current.company_id, 0))
        hit_names = set()
        for stage in stages.values():
            if kind(stage) != "open":
                hit = stage.pk == current_id
            else:
                hit = stage.order <= top
            if hit:
                hit_names.add(stage.name)
        for name in hit_names:
            buckets[name]["count"] += 1
            buckets[name]["total"] += value

    if not include_lost:
        lost_names = {st.name for st in stages.values() if kind(st) == "lost"}
        buckets = {n: b for n, b in buckets.items() if n not in lost_names}

    return sorted(buckets.values(), key=lambda b: (b["order"], b["name"]))
