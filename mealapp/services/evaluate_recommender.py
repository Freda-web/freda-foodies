# mealapp/services/evaluate_recommender.py
from __future__ import annotations
from typing import Dict, List, Tuple, Optional, Set, Any
import random
import math

import numpy as np
from scipy.sparse import csr_matrix
from sklearn.feature_extraction.text import TfidfVectorizer

from mealapp.models import Recipe, RecipeLike


def _safe_text(x: Optional[str]) -> str:
    return (x or "").strip()


def _recipe_text(recipe: Recipe) -> str:
    return " ".join(
        filter(
            None,
            [
                _safe_text(getattr(recipe, "title", "")),
                _safe_text(getattr(recipe, "tags", "")),
                _safe_text(getattr(recipe, "ingredients_text", "")),
                _safe_text(getattr(recipe, "summary", "")),
            ],
        )
    )


def _normalise(v: np.ndarray) -> np.ndarray:
    norm = float(np.linalg.norm(v))
    return v if norm == 0 else (v / norm)


def _avg(xs: List[float]) -> float:
    return float(np.mean(xs)) if xs else 0.0


def split_likes_per_user(
    likes: List[Tuple[int, int]],
    test_ratio: float,
    min_likes: int,
    seed: int,
) -> Tuple[Dict[int, Set[int]], Dict[int, Set[int]]]:
    rng = random.Random(seed)
    by_user: Dict[int, Set[int]] = {}
    for uid, rid in likes:
        by_user.setdefault(int(uid), set()).add(int(rid))

    train: Dict[int, Set[int]] = {}
    test: Dict[int, Set[int]] = {}

    for uid, items_set in by_user.items():
        if len(items_set) < max(min_likes, 2):
            continue

        items = list(items_set)
        rng.shuffle(items)

        split = int(len(items) * (1.0 - test_ratio))
        split = max(1, split)
        split = min(len(items) - 1, split)

        tr = set(items[:split])
        te = set(items[split:])

        if tr and te:
            train[uid] = tr
            test[uid] = te

    return train, test


def precision_at_k(ranked: List[int], truth: Set[int], k: int) -> float:
    topk = ranked[:k]
    if not topk:
        return 0.0
    hits = sum(1 for r in topk if r in truth)
    return float(hits / len(topk))


def recall_at_k(ranked: List[int], truth: Set[int], k: int) -> float:
    if not truth:
        return 0.0
    topk = ranked[:k]
    hits = sum(1 for r in topk if r in truth)
    return float(hits / len(truth))


def hit_rate_at_k(ranked: List[int], truth: Set[int], k: int) -> float:
    return 1.0 if any(r in truth for r in ranked[:k]) else 0.0


def ndcg_at_k(ranked: List[int], truth: Set[int], k: int) -> float:
    topk = ranked[:k]
    if not topk:
        return 0.0
    gains = [1.0 if r in truth else 0.0 for r in topk]
    dcg = sum(g / math.log2(i + 2) for i, g in enumerate(gains))
    ideal = sorted(gains, reverse=True)
    idcg = sum(g / math.log2(i + 2) for i, g in enumerate(ideal))
    return float(dcg / idcg) if idcg > 0 else 0.0


def f1(p: float, r: float) -> float:
    return float(2 * p * r / (p + r)) if (p + r) > 0 else 0.0


def _build_tfidf(recipes: List[Recipe]) -> Tuple[csr_matrix, Dict[int, int], Dict[int, int]]:
    corpus = [_recipe_text(r) for r in recipes]
    vectorizer = TfidfVectorizer(stop_words="english", ngram_range=(1, 2))
    X: csr_matrix = vectorizer.fit_transform(corpus).tocsr()
    id_to_idx = {int(r.id): i for i, r in enumerate(recipes)}
    idx_to_id = {i: int(r.id) for i, r in enumerate(recipes)}
    return X, id_to_idx, idx_to_id


def evaluate_content_based(
    train_items: Set[int],
    X: csr_matrix,
    id_to_idx: Dict[int, int],
    idx_to_id: Dict[int, int],
) -> List[int]:
    idxs = [id_to_idx[rid] for rid in train_items if rid in id_to_idx]
    if not idxs:
        return []

    user_vec = np.asarray(X[idxs].mean(axis=0)).ravel()
    user_vec = _normalise(user_vec)

    raw_scores = X @ user_vec
    scores = np.asarray(raw_scores).ravel()

    candidates = [i for i in range(len(idx_to_id)) if idx_to_id[i] not in train_items]
    ranked = sorted(candidates, key=lambda i: scores[i], reverse=True)
    return [idx_to_id[i] for i in ranked]


def _build_item_cooccurrence(train: Dict[int, Set[int]]) -> Tuple[Dict[int, int], Dict[int, Dict[int, int]]]:
    freq: Dict[int, int] = {}
    co: Dict[int, Dict[int, int]] = {}

    for items in train.values():
        items_list = list(items)
        for i in items_list:
            freq[i] = freq.get(i, 0) + 1

        for a in range(len(items_list)):
            i = items_list[a]
            co.setdefault(i, {})
            for b in range(a + 1, len(items_list)):
                j = items_list[b]
                co.setdefault(j, {})
                co[i][j] = co[i].get(j, 0) + 1
                co[j][i] = co[j].get(i, 0) + 1

    return freq, co


def evaluate_collaborative_item_item(
    train_items: Set[int],
    freq: Dict[int, int],
    co: Dict[int, Dict[int, int]],
) -> List[int]:
    if not train_items:
        return []

    scores: Dict[int, float] = {}
    for i in train_items:
        if i not in co:
            continue
        fi = freq.get(i, 0)
        if fi <= 0:
            continue
        for j, cij in co[i].items():
            if j in train_items:
                continue
            fj = freq.get(j, 0)
            if fj <= 0:
                continue
            sim = float(cij) / math.sqrt(fi * fj)
            scores[j] = scores.get(j, 0.0) + sim

    if not scores:
        return []
    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    return [rid for rid, _ in ranked]


def rank_hybrid(content_ranked: List[int], collab_ranked: List[int], alpha: float = 0.6) -> List[int]:
    alpha = max(0.0, min(1.0, float(alpha)))
    score: Dict[int, float] = {}

    for r, item in enumerate(content_ranked):
        score[item] = score.get(item, 0.0) + alpha * (1.0 / (r + 1))
    for r, item in enumerate(collab_ranked):
        score[item] = score.get(item, 0.0) + (1.0 - alpha) * (1.0 / (r + 1))

    ranked = sorted(score.items(), key=lambda kv: kv[1], reverse=True)
    return [rid for rid, _ in ranked]


def evaluate_offline(
    mode: str = "all",
    k: int = 10,
    test_ratio: float = 0.2,
    min_likes: int = 2,
    seed: int = 42,
    alpha: float = 0.6,
) -> Dict[str, Any]:

    mode = (mode or "all").lower().strip()
    if mode not in {"content", "collaborative", "hybrid", "all"}:
        return {"error": "mode must be one of: content, collaborative, hybrid, all"}

    recipes = list(Recipe.objects.all().order_by("id"))
    if not recipes:
        return {"error": "No recipes found", "n_users_evaluated": 0, "n_recipes": 0}

    likes = list(RecipeLike.objects.values_list("user_id", "recipe_id"))
    train, test = split_likes_per_user(likes, test_ratio=test_ratio, min_likes=min_likes, seed=seed)
    if not train:
        return {"error": "No evaluable users (not enough likes)", "n_users_evaluated": 0, "n_recipes": len(recipes)}

    X = id_to_idx = idx_to_id = None
    if mode in {"content", "hybrid", "all"}:
        X, id_to_idx, idx_to_id = _build_tfidf(recipes)

    freq = co = None
    if mode in {"collaborative", "hybrid", "all"}:
        freq, co = _build_item_cooccurrence(train)

    def run(strategy: str) -> Dict[str, Any]:
        precisions, recalls, hits, ndcgs = [], [], [], []
        n_eval = 0

        for uid, tr_items in train.items():
            truth = test.get(uid, set())
            if not truth:
                continue

            if strategy == "content":
                ranked = evaluate_content_based(tr_items, X, id_to_idx, idx_to_id)  # type: ignore[arg-type]
            elif strategy == "collaborative":
                ranked = evaluate_collaborative_item_item(tr_items, freq, co)  # type: ignore[arg-type]
            else:
                c_rank = evaluate_content_based(tr_items, X, id_to_idx, idx_to_id)  # type: ignore[arg-type]
                cf_rank = evaluate_collaborative_item_item(tr_items, freq, co)  # type: ignore[arg-type]
                ranked = rank_hybrid(c_rank, cf_rank, alpha=alpha)

            if not ranked:
                continue

            n_eval += 1
            precisions.append(precision_at_k(ranked, truth, k))
            recalls.append(recall_at_k(ranked, truth, k))
            hits.append(hit_rate_at_k(ranked, truth, k))
            ndcgs.append(ndcg_at_k(ranked, truth, k))

        p = _avg(precisions)
        r = _avg(recalls)

        return {
            "strategy": strategy.upper(),
            "k": k,
            "precision@k": p,
            "recall@k": r,
            "f1@k": f1(p, r),
            "hit_rate@k": _avg(hits),
            "ndcg@k": _avg(ndcgs),
            "n_users_evaluated": n_eval,
            "n_recipes": len(recipes),
        }

    if mode == "all":
        return {
            "content": run("content"),
            "collaborative": run("collaborative"),
            "hybrid": run("hybrid"),
        }

    return run(mode)
