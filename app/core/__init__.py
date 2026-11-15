"""The common ordering core, shared by every channel and both products.

- A restaurant's own line (the add-on voice agent) works "as that restaurant".
- The VanakkamIQ common number (calls, SMS, WhatsApp; later phases) works "as VanakkamIQ".

Agents, the portals and, later, the REST API and MCP server call these modules; they never query
another product's data themselves. The privacy wall between the two lives here (`Scope`), not in
any AI's instructions. See docs/data-model.md and the requirements spec's "Customer profile and
privacy wall".
"""
