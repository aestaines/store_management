# Organization business selection

Route: organization:index. Actors: authenticated users with personnel.manage in at least one business. Authorization is evaluated before filtering and pagination; no access returns 403. Search case-insensitive registered name or code, max 150 characters. Default 10 rows, shared 10/25/50/100 pagination, clear search preserves page size. Manage links lead to existing scoped overview. Empty search result displays an empty state. Responsive table contained in its own scroll region. No state-changing actions or schema changes.

Regression: test_business_index_search_and_pagination_are_authorized covers 11 local businesses and a foreign business, code search and empty results. CI and product-owner visual acceptance pending. Screenshot evidence to be added.
