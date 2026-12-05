// The old Graphs page is now the Head to head page (src/h2h.ts).
// Old links keep working: this forwards graphs.html?player=..&compare=..
// to h2h.html with the same players.

location.replace(`${import.meta.env.BASE_URL}h2h.html${location.search}${location.hash}`);
