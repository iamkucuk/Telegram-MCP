---
description: Add a new API endpoint to the server and client
---

# Add New API Endpoint

This workflow guides adding a new API endpoint that's exposed to both server and client.

## Steps

1. **Add the endpoint handler in server**
   
   Edit `server/telegram_mcp/__main__.py`:
   ```python
   async def api_your_endpoint(request):
       """Your endpoint description."""
       # Get chat_id from header (required for isolation)
       chat_id_str = request.headers.get("X-Chat-Id")
       if not chat_id_str:
           return JSONResponse({"error": "X-Chat-Id header required"}, status_code=400)
       
       # Your logic here
       return JSONResponse({"result": "..."})
   ```

2. **Register the route**
   
   Find the `Starlette(routes=[...])` section and add:
   ```python
   Route("/api/your-endpoint", api_your_endpoint, methods=["GET"]),  # or POST
   ```

3. **Add the tool in client**
   
   Edit `client/telegram_mcp/__init__.py`:
   ```python
   @mcp.tool()
   async def your_tool() -> dict:
       """Tool description for the agent."""
       if not CHAT_ID:
           raise RuntimeError("TELEGRAM_CHAT_ID environment variable required")
       
       async with httpx.AsyncClient(timeout=30) as client:
           response = await client.get(
               f"{SERVER_URL}/api/your-endpoint",
               headers={"X-Chat-Id": CHAT_ID},
           )
           if response.status_code != 200:
               raise RuntimeError(f"Server error: {response.text}")
           return response.json()
   ```

4. **Update documentation**
   
   - Add to `client/README.md`
   - Add to root `README.md`
   - Update `.agent/rules.md` API table

5. **Deploy and publish**
   
   - Use `/deploy-server` workflow
   - Use `/publish-pypi` workflow
