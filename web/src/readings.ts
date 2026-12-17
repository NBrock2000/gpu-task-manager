// Shape of GET /api/readings. Mirrors gpu_task_manager/readings.py; keep them in step.

export type CardReading = {
  index: number;
  name: string;
  utilization_percent: number;
  vram_used_bytes: number;
  vram_total_bytes: number;
};

export type SystemMemoryReading = {
  used_bytes: number;
  total_bytes: number;
};

export type Readings = {
  system_memory: SystemMemoryReading;
  cards: CardReading[];
};
