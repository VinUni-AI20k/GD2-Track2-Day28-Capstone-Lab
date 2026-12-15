from prometheus_client import Counter, Histogram

TOOL_CALLS = Counter("day28_mcp_tool_calls_total", "Số lời gọi công cụ MCP",
                     ["server", "tool", "outcome"])
TOOL_DENIED = Counter("day28_mcp_tool_denied_total", "Lời gọi công cụ MCP bị từ chối",
                      ["server", "tool", "role"])
TOOL_SECONDS = Histogram("day28_mcp_tool_seconds", "Thời gian xử lý công cụ MCP",
                         ["server", "tool"])
