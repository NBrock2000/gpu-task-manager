# Glossary

**Card**: One physical graphics card visible to a Machine (a Tesla V100 on the Ubuntu VM, an RTX PRO 6000 on the RunPod pod). Everything the app shows about GPUs is either about one Card or a total across all Cards.

**VRAM**: The memory on a Card. Shown per Card and as a total across Cards. Not the same as System memory.

**System memory**: The machine's own RAM, shown only as one total (used / total). It is the only non-Card reading in the app.

**GPU Process**: A process on the machine that is currently using at least one Card. A process that uses no Card does not appear. A GPU Process using two Cards shows up once per Card.

**Power limit**: The maximum power draw a Card is allowed, in watts, anywhere in the Card's own supported range. It is the only Card setting the app can change, and changing it needs the power password. The app is one way to set it, not the only way; a manual command still works.

**Boot power limit**: The Power limit a Card is given each time the Machine starts. Changing a Power limit from the app changes both the live Power limit and the Boot power limit; changing it by manual command changes only the live one. When the two differ, the app says so.

**Thermal throttle**: A Card slowing itself down because it is too hot. It is the only slowdown reason the app shows; slowing down because of the Power limit is expected and not flagged.

**Machine**: A computer whose Cards the page shows. Each install reads only the Machine it runs on (here, the Ubuntu VM); the page can also show other Machines by fetching their install's readings directly from the browser (here, the rented RunPod pod).
