# FlowPilot web application

Use Node 24 and install the locked dependencies. Start the API, worker and scheduler with the [backend setup](../backend/README.md).

```sh
npm ci
npm run dev
```

Open `http://localhost:3000`. The development UI defaults to `http://localhost:8000/api/v1`. Set `NEXT_PUBLIC_FLOWPILOT_API_URL` before building for another API. Production uses `/api/v1` behind the same-origin Caddy proxy.

Choose **First-time setup** to create the installation owner using its bootstrap token. Create a workspace and open **Templates** to run a guided business task, or choose **Workflows → New workflow → Load example** to try the visual canvas. Workspace administrators manage team access in **Team** and integration secrets in **Credentials**.

```sh
npm test
npm run lint
npm exec next typegen
npm exec tsc -- --noEmit
npm run build
```

See the [frontend product report](../docs/FRONTEND_PRODUCT.md) for design, routes, Chrome rehearsal instructions and deployment constraints.
