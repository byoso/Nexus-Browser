#! /usr/bin/env python3

from __future__ import annotations

from base64 import b64encode
from json import JSONDecodeError, loads
from typing import Any, Literal
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen

from models import get_credentials, get_pull_url

RepositoryType = Literal["hosted", "proxy", "group"]
DEFAULT_TIMEOUT = 15


class NexusApiError(Exception):
	"""Raised when a Nexus API request fails."""


class NexusHttpError(NexusApiError):
	"""HTTP error raised by Nexus endpoints with status metadata."""

	def __init__(self, status_code: int, url: str, body: str) -> None:
		super().__init__(f"Nexus API returned HTTP {status_code} for {url}: {body}")
		self.status_code = status_code
		self.url = url
		self.body = body


def _url_without_port(url: str) -> str:
	parsed = urlparse(url)
	if not parsed.scheme or not parsed.hostname:
		return url
	if parsed.port is None:
		return url
	return parsed._replace(netloc=parsed.hostname).geturl()


def _candidate_urls(url: str) -> list[str]:
	urls = [url]
	url_without_port = _url_without_port(url)
	if url_without_port != url:
		urls.append(url_without_port)
	return urls


def _nexus_base_url_from_pull_url(repo_id: str) -> str:
	"""Derive the Nexus server base URL from the repo pull URL."""
	pull_url = get_pull_url(repo_id)
	parsed = urlparse(pull_url)

	if not parsed.scheme or not parsed.netloc:
		raise NexusApiError(
			f"Invalid pull URL for repo '{repo_id}': {pull_url!r}"
		)

	return f"{parsed.scheme}://{parsed.netloc}"


def _nexus_base_url_without_port_from_pull_url(repo_id: str) -> str:
	"""Derive Nexus base URL from pull URL, forcing default HTTPS/HTTP port usage."""
	pull_url = get_pull_url(repo_id)
	parsed = urlparse(pull_url)

	if not parsed.scheme or not parsed.hostname:
		raise NexusApiError(
			f"Invalid pull URL for repo '{repo_id}': {pull_url!r}"
		)

	return f"{parsed.scheme}://{parsed.hostname}"


def _build_auth_header(repo_id: str) -> dict[str, str]:
	"""Build the HTTP Basic auth header using saved credentials."""
	username, password = get_credentials(repo_id)
	token = b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
	return {"Authorization": f"Basic {token}"}


def _get_json(repo_id: str, endpoint: str) -> Any:
	"""Perform an authenticated GET request and decode JSON response."""
	base_url = _nexus_base_url_from_pull_url(repo_id)
	url = f"{base_url}{endpoint}"

	headers = {
		"Accept": "application/json",
		**_build_auth_header(repo_id),
	}
	request = Request(url=url, headers=headers, method="GET")

	try:
		with urlopen(request, timeout=DEFAULT_TIMEOUT) as response:
			payload = response.read().decode("utf-8")
			return loads(payload) if payload else None
	except HTTPError as exc:
		error_body = exc.read().decode("utf-8", errors="replace")
		if not error_body.strip():
			authenticate = exc.headers.get("WWW-Authenticate", "") if exc.headers else ""
			if authenticate:
				error_body = f"WWW-Authenticate: {authenticate}"
		raise NexusHttpError(exc.code, url, error_body) from exc
	except URLError as exc:
		raise NexusApiError(f"Nexus API request failed for {url}: {exc.reason}") from exc
	except JSONDecodeError as exc:
		raise NexusApiError(f"Nexus API returned invalid JSON for {url}") from exc


def _get_json_from_base_url(repo_id: str, base_url: str, endpoint: str) -> Any:
	"""Perform an authenticated GET request against a custom base URL and decode JSON."""
	url = f"{base_url}{endpoint}"

	headers = {
		"Accept": "application/json",
		**_build_auth_header(repo_id),
	}
	request = Request(url=url, headers=headers, method="GET")

	try:
		with urlopen(request, timeout=DEFAULT_TIMEOUT) as response:
			payload = response.read().decode("utf-8")
			return loads(payload) if payload else None
	except HTTPError as exc:
		error_body = exc.read().decode("utf-8", errors="replace")
		if not error_body.strip():
			authenticate = exc.headers.get("WWW-Authenticate", "") if exc.headers else ""
			if authenticate:
				error_body = f"WWW-Authenticate: {authenticate}"
		raise NexusHttpError(exc.code, url, error_body) from exc
	except URLError as exc:
		raise NexusApiError(f"Nexus API request failed for {url}: {exc.reason}") from exc
	except JSONDecodeError as exc:
		raise NexusApiError(f"Nexus API returned invalid JSON for {url}") from exc


def _get_json_from_url(repo_id: str, url: str) -> Any:
	"""Perform an authenticated GET request against an absolute URL and decode JSON."""
	last_error: Exception | None = None
	for candidate_url in _candidate_urls(url):
		headers = {
			"Accept": "application/json",
			**_build_auth_header(repo_id),
		}
		request = Request(url=candidate_url, headers=headers, method="GET")

		try:
			with urlopen(request, timeout=DEFAULT_TIMEOUT) as response:
				payload = response.read().decode("utf-8")
				return loads(payload) if payload else None
		except HTTPError as exc:
			error_body = exc.read().decode("utf-8", errors="replace")
			if not error_body.strip():
				authenticate = exc.headers.get("WWW-Authenticate", "") if exc.headers else ""
				if authenticate:
					error_body = f"WWW-Authenticate: {authenticate}"
			last_error = NexusHttpError(exc.code, candidate_url, error_body)
		except URLError as exc:
			last_error = NexusApiError(f"Nexus API request failed for {candidate_url}: {exc.reason}")
		except JSONDecodeError as exc:
			last_error = NexusApiError(f"Nexus API returned invalid JSON for {candidate_url}")

	if last_error is not None:
		raise last_error
	raise NexusApiError(f"Unable to fetch JSON for {url}")


def _get_text(repo_id: str, endpoint: str, accept: str = "text/plain, text/yaml, application/x-yaml, */*") -> str:
	"""Perform an authenticated GET request and return raw text response."""
	base_url = _nexus_base_url_from_pull_url(repo_id)
	url = f"{base_url}{endpoint}"

	headers = {
		"Accept": accept,
		**_build_auth_header(repo_id),
	}
	request = Request(url=url, headers=headers, method="GET")

	try:
		with urlopen(request, timeout=DEFAULT_TIMEOUT) as response:
			return response.read().decode("utf-8", errors="replace")
	except HTTPError as exc:
		error_body = exc.read().decode("utf-8", errors="replace")
		if not error_body.strip():
			authenticate = exc.headers.get("WWW-Authenticate", "") if exc.headers else ""
			if authenticate:
				error_body = f"WWW-Authenticate: {authenticate}"
		raise NexusHttpError(exc.code, url, error_body) from exc
	except URLError as exc:
		raise NexusApiError(f"Nexus API request failed for {url}: {exc.reason}") from exc


def _get_text_from_base_url(repo_id: str, base_url: str, endpoint: str, accept: str = "text/plain, text/yaml, application/x-yaml, */*") -> str:
	"""Perform an authenticated GET request and return raw text response for a custom base URL."""
	url = f"{base_url}{endpoint}"

	headers = {
		"Accept": accept,
		**_build_auth_header(repo_id),
	}
	request = Request(url=url, headers=headers, method="GET")

	try:
		with urlopen(request, timeout=DEFAULT_TIMEOUT) as response:
			return response.read().decode("utf-8", errors="replace")
	except HTTPError as exc:
		error_body = exc.read().decode("utf-8", errors="replace")
		if not error_body.strip():
			authenticate = exc.headers.get("WWW-Authenticate", "") if exc.headers else ""
			if authenticate:
				error_body = f"WWW-Authenticate: {authenticate}"
		raise NexusHttpError(exc.code, url, error_body) from exc
	except URLError as exc:
		raise NexusApiError(f"Nexus API request failed for {url}: {exc.reason}") from exc


def _get_text_from_url(repo_id: str, url: str, accept: str = "text/plain, text/yaml, application/x-yaml, */*") -> str:
	"""Perform an authenticated GET request against an absolute URL and return raw text."""
	last_error: Exception | None = None
	for candidate_url in _candidate_urls(url):
		headers = {
			"Accept": accept,
			**_build_auth_header(repo_id),
		}
		request = Request(url=candidate_url, headers=headers, method="GET")

		try:
			with urlopen(request, timeout=DEFAULT_TIMEOUT) as response:
				return response.read().decode("utf-8", errors="replace")
		except HTTPError as exc:
			error_body = exc.read().decode("utf-8", errors="replace")
			if not error_body.strip():
				authenticate = exc.headers.get("WWW-Authenticate", "") if exc.headers else ""
				if authenticate:
					error_body = f"WWW-Authenticate: {authenticate}"
			last_error = NexusHttpError(exc.code, candidate_url, error_body)
		except URLError as exc:
			last_error = NexusApiError(f"Nexus API request failed for {candidate_url}: {exc.reason}")

	if last_error is not None:
		raise last_error
	raise NexusApiError(f"Unable to fetch text for {url}")


def _parse_helm_index_yaml(index_yaml: str, repository_name: str) -> list[dict[str, Any]]:
	"""Parse a Helm index.yaml payload and return chart-version items."""
	items: list[dict[str, Any]] = []
	lines = index_yaml.splitlines()

	in_entries = False
	current_chart: str | None = None
	current_item: dict[str, Any] | None = None
	in_urls = False

	def flush_item() -> None:
		nonlocal current_item
		if current_item is None:
			return
		if not current_item.get("name") and current_chart:
			current_item["name"] = current_chart
		items.append(current_item)
		current_item = None

	for raw_line in lines:
		if not raw_line.strip() or raw_line.lstrip().startswith("#"):
			continue

		indent = len(raw_line) - len(raw_line.lstrip(" "))
		stripped = raw_line.strip()

		if not in_entries:
			if stripped == "entries:":
				in_entries = True
			continue

		if indent == 0:
			flush_item()
			break

		if indent == 2 and stripped.endswith(":"):
			flush_item()
			current_chart = stripped[:-1]
			in_urls = False
			continue

		if current_chart is None:
			continue

		if indent == 4 and stripped.startswith("- "):
			flush_item()
			current_item = {
				"name": current_chart,
				"version": "",
				"repository": repository_name,
				"assets": [],
				"lastModified": "",
			}
			in_urls = False
			stripped = stripped[2:].strip()
			if not stripped:
				continue

		if current_item is None:
			continue

		if stripped == "urls:":
			in_urls = True
			continue

		if in_urls and stripped.startswith("-"):
			url_value = stripped[1:].strip().strip('"\'')
			if url_value:
				current_item.setdefault("assets", []).append({"downloadUrl": url_value})
			continue

		if in_urls and indent <= 6:
			in_urls = False

		if ":" not in stripped:
			continue

		key, value = stripped.split(":", 1)
		key = key.strip()
		value = value.strip().strip('"\'')

		if key == "name" and value:
			current_item["name"] = value
		elif key == "version":
			current_item["version"] = value
		elif key in ("created", "lastModified"):
			current_item["lastModified"] = value

	flush_item()
	return items


def list_helm_proxy_index(repo_id: str, repository_name: str = "helm-proxy") -> list[dict[str, Any]]:
	"""Read /repository/<repo>/index.yaml and return normalized chart-version items."""
	endpoint = f"/repository/{repository_name}/index.yaml"
	# Prefer host-only base URL first (no explicit port), then fallback to configured pull_url base.
	try:
		base_url_no_port = _nexus_base_url_without_port_from_pull_url(repo_id)
		index_text = _get_text_from_base_url(repo_id, base_url_no_port, endpoint)
	except NexusApiError:
		index_text = _get_text(repo_id, endpoint)
	items = _parse_helm_index_yaml(index_text, repository_name)
	if not items:
		raise NexusApiError(f"No chart entries found in /repository/{repository_name}/index.yaml")
	return items


def list_docker_group_catalog(repo_id: str, repository_name: str = "docker-private") -> list[dict[str, Any]]:
	"""Read /repository/<repo>/v2/_catalog and normalize docker repositories list."""
	endpoint = f"/repository/{repository_name}/v2/_catalog"

	try:
		base_url_no_port = _nexus_base_url_without_port_from_pull_url(repo_id)
		catalog = _get_json_from_base_url(repo_id, base_url_no_port, endpoint)
		base_for_urls = base_url_no_port
	except NexusApiError:
		catalog = _get_json(repo_id, endpoint)
		base_for_urls = _nexus_base_url_from_pull_url(repo_id)

	if not isinstance(catalog, dict):
		raise NexusApiError("Unexpected response format for docker-group catalog")

	repository_names = catalog.get("repositories", [])
	if not isinstance(repository_names, list):
		raise NexusApiError("Unexpected docker-group catalog payload")

	rows: list[dict[str, Any]] = []
	for name in repository_names:
		repo_name = str(name)
		rows.append(
			{
				"name": repo_name,
				"format": "docker",
				"type": "registry",
				"url": f"{base_for_urls}/repository/{repository_name}/v2/{repo_name}",
				"size": "",
				"attributes": {"source": "docker-group-catalog", "repository": repository_name},
			}
		)

	return rows


def _category_label_from_url(category_url: str) -> str:
	parsed = urlparse(category_url)
	parts = [part for part in parsed.path.split("/") if part]
	if "repository" in parts:
		repository_index = parts.index("repository")
		if repository_index + 1 < len(parts):
			return parts[repository_index + 1]
	if parts:
		return parts[-1]
	return category_url


def _docker_catalog_rows_from_url(category_url: str, catalog: dict[str, Any]) -> list[dict[str, Any]]:
	repository_names = catalog.get("repositories", [])
	if not isinstance(repository_names, list):
		raise NexusApiError("Unexpected docker catalog payload")

	base_catalog_url = category_url.rstrip("/")
	if base_catalog_url.endswith("/_catalog"):
		base_catalog_url = base_catalog_url[: -len("/_catalog")]

	rows: list[dict[str, Any]] = []
	for name in repository_names:
		repo_name = str(name)
		rows.append(
			{
				"name": repo_name,
				"format": "docker",
				"type": "registry",
				"url": f"{base_catalog_url}/{repo_name}",
				"size": "",
				"attributes": {"source": "docker-catalog", "category_url": category_url},
			}
		)

	return rows


def fetch_category_payload(repo_id: str, category_name: str, category_url: str) -> dict[str, Any]:
	"""Fetch category content based on its URL and return a normalized payload descriptor."""
	normalized_url = category_url.strip()
	if not normalized_url:
		raise NexusApiError("Category URL is empty")

	parsed = urlparse(normalized_url)
	path = parsed.path.rstrip("/")

	if path.endswith("/index.yaml"):
		index_text = _get_text_from_url(repo_id, normalized_url)
		items = _parse_helm_index_yaml(index_text, category_name or _category_label_from_url(normalized_url))
		if not items:
			raise NexusApiError(f"No chart entries found in {normalized_url}")
		return {
			"kind": "helm",
			"items": items,
			"label": category_name or _category_label_from_url(normalized_url),
		}

	if path.endswith("/v2/_catalog"):
		catalog = _get_json_from_url(repo_id, normalized_url)
		if not isinstance(catalog, dict):
			raise NexusApiError("Unexpected response format for docker catalog")
		return {
			"kind": "repositories",
			"items": _docker_catalog_rows_from_url(normalized_url, catalog),
		}

	if path.endswith("/service/rest/v1/repositories") or "/service/rest/v1/repositories/" in path:
		result = _get_json_from_url(repo_id, normalized_url)
		return {
			"kind": "repositories",
			"items": result,
		}

	raise NexusApiError(
		f"Unsupported category URL: {normalized_url}. Supported URLs end with index.yaml, /v2/_catalog or /service/rest/v1/repositories"
	)


def _apply_repository_filters(
	repositories: list[dict[str, Any]],
	format_name: str | None = None,
	repository_type: RepositoryType | None = None,
	name_contains: str | None = None,
) -> list[dict[str, Any]]:
	"""Apply optional client-side filters on a repositories list."""
	filtered = repositories

	if format_name:
		filtered = [repo for repo in filtered if repo.get("format") == format_name]

	if repository_type:
		filtered = [repo for repo in filtered if repo.get("type") == repository_type]

	if name_contains:
		name_query = name_contains.lower()
		filtered = [
			repo
			for repo in filtered
			if name_query in str(repo.get("name", "")).lower()
		]

	return filtered


def list_repositories(
	repo_id: str,
	repository_name: str | None = None,
	format_name: str | None = None,
	repository_type: RepositoryType | None = None,
	name_contains: str | None = None,
) -> list[dict[str, Any]] | dict[str, Any]:
	"""
	List repositories visible to the authenticated user.

	API-supported filter:
	- repository_name: calls /repositories/{repositoryName} when provided.

	Client-side optional filters (applied only when repository_name is not set):
	- format_name
	- repository_type
	- name_contains
	"""
	if repository_name:
		repository = _get_json(repo_id, f"/service/rest/v1/repositories/{repository_name}")
		if not isinstance(repository, dict):
			raise NexusApiError("Unexpected response format for repository by name")
		return repository

	repositories = _get_json(repo_id, "/service/rest/v1/repositories")
	if not isinstance(repositories, list):
		raise NexusApiError("Unexpected response format for repositories list")

	return _apply_repository_filters(
		repositories,
		format_name=format_name,
		repository_type=repository_type,
		name_contains=name_contains,
	)


def list_docker_catalog(
	repo_id: str,
	format_name: str | None = None,
	repository_type: RepositoryType | None = None,
	name_contains: str | None = None,
) -> list[dict[str, Any]]:
	"""List docker repositories from the registry catalog endpoint (/v2/_catalog)."""
	if format_name and format_name != "docker":
		return []
	if repository_type is not None:
		# Docker registry catalog does not expose hosted/proxy/group typing.
		return []

	catalog = _get_json(repo_id, "/v2/_catalog")
	if not isinstance(catalog, dict):
		raise NexusApiError("Unexpected response format for docker catalog")

	repository_names = catalog.get("repositories", [])
	if not isinstance(repository_names, list):
		raise NexusApiError("Unexpected docker catalog payload")

	base_url = _nexus_base_url_from_pull_url(repo_id)
	rows: list[dict[str, Any]] = []
	for name in repository_names:
		repo_name = str(name)
		if name_contains and name_contains.lower() not in repo_name.lower():
			continue
		rows.append(
			{
				"name": repo_name,
				"format": "docker",
				"type": "registry",
				"url": f"{base_url}/v2/{repo_name}",
				"size": "",
				"attributes": {"source": "docker-catalog"},
			}
		)

	return rows


def list_repositories_with_fallback(
	repo_id: str,
	repository_name: str | None = None,
	format_name: str | None = None,
	repository_type: RepositoryType | None = None,
	name_contains: str | None = None,
) -> list[dict[str, Any]] | dict[str, Any]:
	"""Try Nexus REST repositories API, fallback to docker catalog on common REST failures."""
	try:
		return list_repositories(
			repo_id,
			repository_name=repository_name,
			format_name=format_name,
			repository_type=repository_type,
			name_contains=name_contains,
		)
	except NexusHttpError as exc:
		# In docker-only contexts, /service/rest/v1/* may be unavailable or blocked
		# (401/403) and some gateways return HTML 400/404 responses.
		if exc.status_code in (400, 401, 403, 404):
			return list_docker_catalog(
				repo_id,
				format_name=format_name,
				repository_type=repository_type,
				name_contains=name_contains,
			)
		raise


def search_helm_charts(
	repo_id: str,
	repository_name: str | None = None,
	chart_name: str | None = None,
	continuation_token: str | None = None,
	limit: int = 50,
) -> dict[str, Any]:
	"""Search Helm charts in a given Nexus Helm repository."""
	params: dict[str, str] = {
		"format": "helm",
	}
	if repository_name:
		params["repository"] = repository_name
	if chart_name:
		params["name"] = chart_name
	if continuation_token:
		params["continuationToken"] = continuation_token
	if limit > 0:
		params["limit"] = str(limit)

	endpoint = f"/service/rest/v1/search?{urlencode(params)}"
	try:
		result = _get_json(repo_id, endpoint)
	except NexusHttpError as exc:
		# Some Nexus deployments reject `repository=` for helm search depending on format/plugins.
		# Retry once without repository filter to still allow helm chart lookup.
		if exc.status_code == 400 and "repository" in params:
			fallback_params = dict(params)
			fallback_params.pop("repository", None)
			fallback_endpoint = f"/service/rest/v1/search?{urlencode(fallback_params)}"
			result = _get_json(repo_id, fallback_endpoint)
		else:
			raise
	if not isinstance(result, dict):
		raise NexusApiError("Unexpected response format for Helm search")
	return result


def list_helm_charts_paginated(
	repo_id: str,
	repository_name: str | None = None,
	chart_name: str | None = None,
	continuation_token: str | None = None,
	limit: int = 50,
) -> dict[str, Any]:
	"""Return one page of Helm chart search results and continuation token."""
	search_result = search_helm_charts(
		repo_id=repo_id,
		repository_name=repository_name,
		chart_name=chart_name,
		continuation_token=continuation_token,
		limit=limit,
	)

	items = search_result.get("items", [])
	if not isinstance(items, list):
		raise NexusApiError("Unexpected Helm search payload: 'items' is not a list")

	next_token = search_result.get("continuationToken")
	if next_token is not None and not isinstance(next_token, str):
		next_token = str(next_token)

	return {
		"items": [item for item in items if isinstance(item, dict)],
		"next_token": next_token,
		"fetched_count": len(items),
	}


def get_repository_settings(repo_id: str) -> list[dict[str, Any]]:
	"""Return complete settings for all repositories."""
	return _get_json(repo_id, "/service/rest/v1/repositorySettings")


def get_repository_details(
	repo_id: str,
	format_name: str,
	repository_type: RepositoryType,
	repository_name: str,
) -> dict[str, Any]:
	"""
	Get complete repository details for a given format/type/name triple.

	API path:
	/service/rest/v1/repositories/{format}/{type}/{repositoryName}
	"""
	endpoint = (
		"/service/rest/v1/repositories/"
		f"{format_name}/{repository_type}/{repository_name}"
	)
	return _get_json(repo_id, endpoint)


def list_repository_details(
	repo_id: str,
	repository_name: str | None = None,
	format_name: str | None = None,
	repository_type: RepositoryType | None = None,
	name_contains: str | None = None,
) -> list[dict[str, Any]]:
	"""
	Fetch full repository details for one or many repositories.

	Resolution strategy:
	- If format/type/name are all provided, request a single details endpoint directly.
	- Otherwise, list candidate repositories first and resolve details for each candidate.
	"""
	if repository_name and format_name and repository_type:
		details = get_repository_details(
			repo_id,
			format_name=format_name,
			repository_type=repository_type,
			repository_name=repository_name,
		)
		if not isinstance(details, dict):
			raise NexusApiError("Unexpected response format for repository details")
		return [details]

	candidates = list_repositories(
		repo_id,
		repository_name=repository_name,
		format_name=format_name,
		repository_type=repository_type,
		name_contains=name_contains,
	)

	candidate_list: list[dict[str, Any]]
	if isinstance(candidates, dict):
		candidate_list = [candidates]
	elif isinstance(candidates, list):
		candidate_list = [item for item in candidates if isinstance(item, dict)]
	else:
		raise NexusApiError("Unexpected response format when listing repositories")

	results: list[dict[str, Any]] = []
	for candidate in candidate_list:
		candidate_name = str(candidate.get("name", ""))
		candidate_format = str(candidate.get("format", ""))
		candidate_type = str(candidate.get("type", "")).lower()

		if not candidate_name or not candidate_format or not candidate_type:
			continue
		if candidate_type not in ("hosted", "proxy", "group"):
			continue

		details = get_repository_details(
			repo_id,
			format_name=candidate_format,
			repository_type=candidate_type,
			repository_name=candidate_name,
		)
		if isinstance(details, dict):
			results.append(details)

	return results
