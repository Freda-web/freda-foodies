from django.core.management.base import BaseCommand
from django.db import transaction
from collections import Counter
import math
import re

from mealapp.models import Recipe, RecipeEmbedding

TOKEN_RE = re.compile(r"[A-Za-z]+")  # simple word tokens


def tokenize(text):
    if not text:
        return []
    return [t.lower() for t in TOKEN_RE.findall(text)]


def recipe_text(r):
    parts = [
        r.title or "",
        getattr(r, "ingredients_text", "") or "",
        getattr(r, "tags", "") or "",
        getattr(getattr(r, "cuisine", None), "name", "") or "",
    ]
    return " ".join(parts)


class Command(BaseCommand):
    help = "Build content TF-IDF index for recipes (no sklearn dependency)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--index-version",
            default="v1",
            help="Index version label stored on RecipeEmbedding.version",
        )
        parser.add_argument(
            "--min-weight",
            type=float,
            default=0.01,
            help="Prune weights smaller than this (default: 0.01).",
        )
        parser.add_argument(
            "--norm-after-prune",
            action="store_true",
            help="If set, compute L2 norm from the pruned vector (default keeps current behaviour).",
        )

    @transaction.atomic
    def handle(self, *args, **opts):
        # Django converts --index-version -> opts['index_version']
        version = opts["index_version"]
        min_weight = float(opts["min_weight"])
        norm_after_prune = bool(opts["norm_after_prune"])

        qs = Recipe.objects.all().select_related("cuisine")

        # Build docs in memory (fine for small/medium datasets).
        # If you get huge later, we can refactor to 2-pass streaming.
        docs = []
        for r in qs:
            tokens = tokenize(recipe_text(r))
            docs.append((r, tokens))

        # Document Frequency (DF)
        df = Counter()
        for _, tokens in docs:
            df.update(set(tokens))

        N = len(docs) or 1

        created, updated = 0, 0

        for r, tokens in docs:
            tf = Counter(tokens)
            vec = {}

            tok_len = max(1, len(tokens))
            for term, f in tf.items():
                # smoothed IDF
                idf = math.log((N + 1) / (df[term] + 1)) + 1.0
                vec[term] = (f / tok_len) * idf

            # Compute full-vector norm first (this matches your current behaviour)
            full_norm = math.sqrt(sum(w * w for w in vec.values())) or 1.0

            # Prune tiny weights to keep JSON small
            pruned = {t: round(w, 6) for t, w in vec.items() if w >= min_weight}

            # Optional: make norm consistent with the saved vector
            if norm_after_prune:
                norm = math.sqrt(sum(w * w for w in pruned.values())) or 1.0
            else:
                norm = full_norm

            _, was_created = RecipeEmbedding.objects.update_or_create(
                recipe=r,
                defaults={"vector": pruned, "norm": norm, "version": version},
            )
            created += int(was_created)
            updated += int(not was_created)

        self.stdout.write(
            self.style.SUCCESS(
                f"Index built. N={N}. Created={created}, Updated={updated}, Version={version}"
            )
        )
