// The old Graphs page is now the Head to head page (src/pages/h2h/main.ts).
// Old links keep working: this forwards graphs.html?player=..&compare=..
// to h2h with the same players.

location.replace(`${import.meta.env.BASE_URL}h2h${location.search}${location.hash}`);
