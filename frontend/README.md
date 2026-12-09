# FlowPilot visual builder

From `frontend/`, use the Node version in `.nvmrc` and install the locked dependencies.

```sh
npm ci
npm run dev
```

Open http://localhost:3000. The browser connects to `http://localhost:8000/api/v1` by default. Start the API, worker, and scheduler using the [backend setup](../backend/README.md). To use a different API, set `NEXT_PUBLIC_FLOWPILOT_API_URL` before starting development or building for production. For a same-origin deployment, set it to `/api/v1` and route that prefix to FastAPI. For a separate local API origin, use the same hostname on both URLs and allow the frontend origin in `CORS_ORIGINS` so the browser can send the session cookie.

On a fresh installation, choose **First-time setup** and enter the administrator email, password, and server-configured bootstrap token. Sign in with that account on later visits. Use the workspace menu to switch workspaces or create one. Owners and admins can invite colleagues and manage eligible roles in **Members**. Copy an invitation link while the dialog is open and share it directly with the intended recipient. **Forgot password?** requests an email reset link when SMTP is configured on the API.

Choose **Load example** for a workflow that routes an order based on its priority. Save it, choose **Run**, and start the execution with the supplied JSON. **Executions** shows the selected branch and its output. In **Builder**, use the node palette and connect nodes on the canvas or from the inspector. Set interval scheduling and manage webhook tokens in workflow settings.

```sh
npm run lint
npx tsc --noEmit
npm run build
npm run start
```
