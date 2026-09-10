const fs = require('fs');

const content = fs.readFileSync('backend/app/static/index.html', 'utf8');
const scriptMatch = content.match(/<script>([\s\S]*?)<\/script>/);

if (scriptMatch) {
    const scriptContent = scriptMatch[1];
    try {
        // use Function constructor to parse it and catch syntax errors
        new Function(scriptContent);
        console.log("No syntax errors found.");
    } catch (e) {
        console.error("Syntax error:", e);
    }
} else {
    console.log("No script tag found");
}
