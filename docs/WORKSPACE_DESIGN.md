# AESBizNiz workspace design

Use Organization Management → Job Positions as the reference for lists and View Personnel → Assign Personnel for the page header. Settings and Business Users show the pattern for tabs.

## Adding a module

1. Register the module in the permission-filtered sidebar with a label, icon and route prefixes. The breadcrumb uses that same navigation. Enforce permissions and business scope in the view.
2. Extend `base.html`. Supply `title` for the browser and `heading` for the single page heading. Use `heading_detail` for context and `heading_actions` for a short primary action. The base provides the breadcrumb and patterned gradient.
3. Prefer `generic_list.html` for a directory. For custom tabs, use a card with `org-panel`, a section title and count in `org-heading`, and a GET form with `org-toolbar`. Give every control an accessible label. Use `partials/_filter_actions.html` for apply and clear.
4. Wrap each `table org-table table-hover` in `table-responsive`. Use `org-pill` with a written status and `org-icon` with a title and accessible name for row actions. Reserve danger styling for destructive actions.
5. Order and paginate the authorized queryset using `listing_pagination`. Include `partials/_pagination.html` inside the card. Preserve tab, filters and page size when paging. Start on the first page after changing filters.
6. Use the existing palette variables in `static/css/app.css`. Check light and dark modes at desktop, tablet and phone widths. Wide tables may scroll inside their own panels. The document should fit the viewport.

The checkout terminal keeps its compact gradient to protect cart space. Print, authentication and error layouts keep their purpose-specific hierarchy. Run the browser smoke suite against the isolated test database before shipping.
