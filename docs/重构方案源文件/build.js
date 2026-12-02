const fs = require('fs');
const katex = require('katex');
let s = fs.readFileSync('report.html', 'utf8');
const opts = (d) => ({ displayMode: d, throwOnError: true, strict: 'ignore', output: 'html' });
s = s.replace(/\$\$([\s\S]+?)\$\$/g, (m, t) => katex.renderToString(t, opts(true)));
s = s.replace(/\$([^$\n]+?)\$/g, (m, t) => katex.renderToString(t, opts(false)));
fs.writeFileSync('report.built.html', s);
console.log('ok', s.length);
