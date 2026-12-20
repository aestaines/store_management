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

## Manage Appointment and other history pages

Use Organization Management → Job Positions → View personnel → Manage appointment as the reference. The breadcrumb returns to the position roster. The gradient identifies the employee and business, with Reporting relationships as a secondary destination. Keep the current appointment and edit form above the history so a search cannot change the record being edited.

- Use one visible field per choice. Include `organization/searchable_select.html` and load `js/searchable-select.js` once. Keep a labelled native select for validation and for browsers without JavaScript. Place search inside the open dropdown. Show names and codes together when names can repeat. For optional units, keep an explicit No unit assigned option.
- Scope choices to active records in the authorized business on both GET and POST. Search matches the displayed name or code. Use Arrow Down and Enter to choose a result, or Escape to close. Enter in a search field must never submit an appointment.
- Keep the current record first, followed by ended appointments from newest to oldest by creation time. Break ties by descending record ID. Show the matching count, status text and start and end dates. Distinguish an empty history from a search with no matches.
- Filter by position or unit name or code and by Current or Ended status. Keep the filters across pages. Default to 10 rows, with 25, 50 and 100 available. Use `page_anchor="history"` with the shared pagination partial to return to the table. Changing filters starts on page one.
- Check desktop and mobile layouts, light and dark palettes, keyboard selection, stale edits, clearing an optional unit and two businesses with similarly named records. Saving a transfer preserves prior appointments and does not assign a system role.
