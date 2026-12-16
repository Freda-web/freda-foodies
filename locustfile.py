from locust import HttpUser, task, between

class MealPlannerUser(HttpUser):
    wait_time = between(1, 3)

    @task
    def load_home(self):
        self.client.get("/")

    @task
    def load_recipes(self):
        self.client.get("/recipes/")

    @task
    def search_recipes(self):
        self.client.get("/recipes/?q=pasta")
