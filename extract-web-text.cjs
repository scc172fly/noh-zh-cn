const fs = require("node:fs");
const acorn = require("internal/deps/acorn/acorn/dist/acorn");

const source = fs.readFileSync(0, "utf8");
const ast = acorn.parse(source, { ecmaVersion: "latest", sourceType: "module" });
const textProperties = new Set([
    "children", "title", "subtitle", "description",
    "message", "label", "placeholder", "aria-label", "alt", "caption",
]);
const newsStart = source.search(/const [\w$]+=\[\{id:"0\.13\.5",version:"0\.13\.5",date:/);
const newsEnd = source.indexOf("];", newsStart) + 2;
const conductStart = source.search(/const [\w$]+=\[\{id:"phil/);
const conductEnd = source.indexOf("Last Updated: September 7, 2026", conductStart);
const conductDataEnd = source.indexOf(";", source.indexOf('Outcomes at 1-2 conduct points', conductStart));
if (newsStart < 0 || newsEnd <= newsStart || conductStart < 0 || conductEnd <= conductStart) {
    throw new Error("Couldn't locate the separately handled patch notes and code of conduct");
}
const phrases = [];
const includeConduct = process.argv.includes("--include-conduct");
const conductProperties = new Set(["name", "text", "report", "dontReport", "note", "violation", "duration", "outcome"]);

function visit(node, property) {
    if (!node || typeof node !== "object") return;
    if (node.type === "Literal" && typeof node.value === "string") {
        if (
            (textProperties.has(property) ||
              (includeConduct && node.start >= conductStart && node.start < conductDataEnd &&
                (conductProperties.has(property) || (!property && node.value.length > 20)))) &&
            !((node.start >= newsStart && node.start < newsEnd) ||
              (!includeConduct && node.start >= conductStart && node.start < conductEnd + 80))
        ) {
            phrases.push([node.start, node.end, node.value]);
        }
        return;
    }
    if (node.type === "Property" && !node.computed) {
        visit(node.value, node.key.name ?? node.key.value);
        return;
    }
    if (node.type === "ArrayExpression") {
        for (const element of node.elements) visit(element, property);
        return;
    }
    if (node.type === "ConditionalExpression") {
        visit(node.test);
        visit(node.consequent, property);
        visit(node.alternate, property);
        return;
    }
    for (const value of Object.values(node)) {
        if (Array.isArray(value)) {
            for (const child of value) visit(child);
        } else {
            visit(value);
        }
    }
}

visit(ast);
process.stdout.write(JSON.stringify(phrases));
