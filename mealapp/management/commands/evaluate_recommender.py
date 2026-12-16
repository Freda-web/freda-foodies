# mealapp/management/commands/evaluate_recommender.py

from django.core.management.base import BaseCommand
from mealapp.services.evaluate_recommender import evaluate_offline

class Command(BaseCommand):
    help = "Run offline evaluation (content / collaborative / hybrid / all)"

    def add_arguments(self, parser):
        parser.add_argument("--mode", type=str, default="all", help="content | collaborative | hybrid | all")
        parser.add_argument("--k", type=int, default=10, help="Top-K cutoff (default 10)")
        parser.add_argument("--test-ratio", type=float, default=0.2, help="Held-out ratio (default 0.2)")
        parser.add_argument("--min-likes", type=int, default=2, help="Min likes per user (default 2)")
        parser.add_argument("--seed", type=int, default=42, help="Random seed (default 42)")
        parser.add_argument("--alpha", type=float, default=0.6, help="Hybrid blend weight (default 0.6)")

    def handle(self, *args, **opts):
        mode = (opts["mode"] or "all").lower().strip()

        results = evaluate_offline(
            mode=mode,
            k=opts["k"],
            test_ratio=opts["test_ratio"],
            min_likes=opts["min_likes"],
            seed=opts["seed"],
            alpha=opts["alpha"],
        )

        def print_block(title: str, res: dict):
            self.stdout.write(f"\n{title}\n")
            self.stdout.write(f"Users evaluated: {res.get('n_users_evaluated')}")
            self.stdout.write(f"Recipes in catalog: {res.get('n_recipes')}\n")
            for key in ["precision@k", "recall@k", "f1@k", "hit_rate@k", "ndcg@k"]:
                val = res.get(key)
                if isinstance(val, float):
                    self.stdout.write(f"{key:>15}: {val:.4f}")
                else:
                    self.stdout.write(f"{key:>15}: {val}")

        if isinstance(results, dict) and "error" in results:
            self.stdout.write(self.style.ERROR(f"\nError: {results['error']}\n"))
            return

        if mode == "all":
            print_block("Offline Recommender Evaluation (CONTENT)", results["content"])
            print_block("Offline Recommender Evaluation (COLLABORATIVE)", results["collaborative"])
            print_block("Offline Recommender Evaluation (HYBRID)", results["hybrid"])
        else:
            print_block(f"Offline Recommender Evaluation ({mode.upper()})", results)

        self.stdout.write("")
