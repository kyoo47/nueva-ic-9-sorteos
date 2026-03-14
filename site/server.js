// C:\Users\leudy\LOTERIA\ocr-bot\server.js
const express = require("express");
const http = require("http");
const { Server } = require("socket.io");
const path = require("path");

const app = express();
const server = http.createServer(app);
const io = new Server(server);

// log para saber qué servidor está respondiendo
app.use((req, _res, next) => { console.log("REQ", req.method, req.url); next(); });

// servir la carpeta SITE
const SITE = path.join(__dirname, "site");
console.log("Serving from:", SITE);
app.use(express.static(SITE, { extensions: ["html"] }));

// ruta explícita a remote.html
app.get("/remote.html", (_req, res) => res.sendFile(path.join(SITE, "remote.html")));

// NADA de catch-all arriba. Si lo tienes, déjalo al final.
// app.get("*", (_req, res) => res.sendFile(path.join(SITE, "index.html")));

io.on("connection", () => {});
const PORT = 3000;
server.listen(PORT, () => console.log(`Listening on http://localhost:${PORT}`));












































