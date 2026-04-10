#! /usr/bin/env python3

from dataclasses import dataclass, field
from typing import List
from pathlib import Path

from silly_engine.data_validation import ValidatedWithId
from silly_engine.jsondb import Collection, JsonDb

DB_PATH = Path("~/.local/share/geninstaller-applications/.data/Nexus_Browser/nexus_browser.json").expanduser()

@dataclass
class Repo(ValidatedWithId):
    name: str = "Nexus repo name"
    username: str = ""
    password: str = ""
    push_url: str = ""
    pull_url: str = ""
    description: str = ""
    categories_ids: List[str] = field(default_factory=list)

@dataclass
class Category(ValidatedWithId):
    name: str = ""
    url: str = ""
    repo_id: str = ""

@dataclass
class Settings(ValidatedWithId):
    """Singleton"""
    last_selected_repo_id: str = ""
    last_selected_repo_name: str = ""

jsondb = JsonDb(DB_PATH, autosave=True)

Repos: Collection[Repo] = jsondb.collection("repos", model=Repo)
Categories: Collection[Category] = jsondb.collection("categories", model=Category)
SettingsCollection: Collection[Settings] = jsondb.collection("settings", model=Settings)




def register_last_selected_repo(repo_id: str, repo_name: str):
    if SettingsCollection.first() is None:
        SettingsCollection.insert(Settings())
    settings = SettingsCollection.first()
    settings.last_selected_repo_id = repo_id
    settings.last_selected_repo_name = repo_name
    SettingsCollection.insert_or_replace(settings)
    jsondb.save()

def get_last_selected_repo_id() -> str:
    settings = SettingsCollection.first()
    if settings is None:
        return ""
    return settings.last_selected_repo_id

def add_repo(repo: Repo) -> Repo:
    created_repo = Repos.insert(repo)
    jsondb.save()
    return created_repo

def delete_repo(repo_id: str):
    Categories.filter_delete(lambda category: category.get("repo_id") == repo_id)
    Repos.delete(repo_id)
    jsondb.save()

def update_repo(repo_id: str, repo: Repo):
    Repos.update(repo, _id=repo_id)
    jsondb.save()

def get_repo(repo_id: str) -> Repo:
    return Repos.get(repo_id)

def get_repos() -> list[Repo]:
    return Repos.all()

def get_category(category_id: str) -> Category | None:
    return Categories.get(category_id)

def get_categories(repo_id: str | None = None) -> list[Category]:
    if repo_id is None:
        return list(Categories.all())
    return list(Categories.filter(lambda category: category.get("repo_id") == repo_id))

def sync_repo_categories(repo_id: str) -> Repo:
    repo = get_repo(repo_id)
    categories = get_categories(repo_id)
    repo.categories_ids = [category._id for category in categories]
    Repos.update(repo, _id=repo_id)
    jsondb.save()
    return repo

def add_category(category: Category) -> Category:
    created_category = Categories.insert(category)
    repo = get_repo(created_category.repo_id)
    if created_category._id not in repo.categories_ids:
        repo.categories_ids.append(created_category._id)
        Repos.update(repo, _id=repo._id)
    jsondb.save()
    return created_category

def update_category(category_id: str, category: Category) -> Category:
    current_category = get_category(category_id)
    if current_category is None:
        raise KeyError(f"Unknown category id: {category_id}")

    category._id = category_id
    category.repo_id = current_category.repo_id
    updated_category = Categories.update(category, _id=category_id)
    sync_repo_categories(category.repo_id)
    return updated_category

def delete_category(category_id: str):
    category = get_category(category_id)
    if category is None:
        return

    Categories.delete(category_id)
    repo = get_repo(category.repo_id)
    if category_id in repo.categories_ids:
        repo.categories_ids.remove(category_id)
        Repos.update(repo, _id=repo._id)
    jsondb.save()


def select_repo(repo_id: str) -> Repo:
    return Repos.get(repo_id)

def get_credentials(repo_id: str) -> tuple[str, str]:
    repo = get_repo(repo_id)
    return repo.username, repo.password

def get_push_url(repo_id: str) -> str:
    repo = get_repo(repo_id)
    return repo.push_url

def get_pull_url(repo_id: str) -> str:
    repo = get_repo(repo_id)
    return repo.pull_url
