# UrbanFlow – Smart City Traffic Visualizer (3D)

**An Interactive 3D Smart City Traffic Simulation Built with Python and OpenGL**

UrbanFlow is an interactive 3D smart city traffic visualization project developed using Python, PyOpenGL, and GLUT. It simulates an urban environment with animated vehicles, traffic signals, pedestrians, city infrastructure, and dynamic environmental effects.

This project is a 3D redesign of my original Computer Graphics project, developed to explore 3D modelling, geometric transformations, lighting, animation, camera systems, and interactive visualization.

## Project Screenshots

### Day Environment
![UrbanFlow Day Environment](day.png)

### Night Environment
![UrbanFlow Night Environment](night.png)

### Rain Environment
![UrbanFlow Rain Environment](rain.png)

### Street-Level View
![UrbanFlow Street View](street.png)

## Key Features

### 1. Procedural 3D City Environment
- Multiple architectural styles, including glass towers, residential buildings, offices, commercial structures, and low-rise buildings.
- Procedurally generated building details and illuminated windows.
- Different city districts, including residential, commercial, business, and park areas.
- Urban elements such as trees, hedges, streetlights, benches, bus shelters, signs, and billboards.

### 2. Roads and Urban Infrastructure
- Detailed four-way road intersection.
- Elevated flyover with supporting pillars, parapets, and street lighting.
- Zebra crossings, lane markings, turn arrows, and parking bays.
- Road medians, kerbs, tactile paving, and yellow box-junction markings.
- Pedestrian facilities and street furniture.

### 3. Animated Traffic Simulation
- Multiple vehicle types, including sedans, hatchbacks, buses, trucks, and ambulances.
- Animated vehicle movement with rotating wheels.
- Detailed vehicle components, including windows, bumpers, mirrors, headlights, and wheel rims.
- Traffic signal management and emergency vehicle priority handling.

### 4. Pedestrians and Park Environment
- Animated pedestrians with moving limbs.
- Pedestrian crossing activity.
- Landscaped park with pathways, flowerbeds, trees, and a fountain.
- Additional park elements, including pergolas and benches.

### 5. Dynamic Environment and Visual Effects
- Day and night environments.
- Dynamic lighting and illuminated buildings.
- Vehicle headlights and lighting effects.
- Rain and lightning effects.
- Fog, reflections, and shadow effects.
- Sky environment featuring sun and moon elements.

### 6. Interactive Camera System

Five camera modes are available:

| Key | Camera Mode |
|---|---|
| `1` | Hero View |
| `2` | Aerial View |
| `3` | Street-Level View |
| `4` | Follow Vehicle |
| `5` | Cinematic View |

Additional camera features include smooth transitions, an introductory camera movement, and scene-aware positioning.

### 7. Graphics Quality Settings

Press `Q` to cycle through three graphics quality settings:

- High
- Medium
- Low

## Computer Graphics Concepts and Techniques

This project demonstrates the practical application of several Computer Graphics concepts:

- **3D Geometric Primitives:** Constructing buildings, roads, vehicles, trees, and other objects using geometric primitives.
- **3D Transformations:** Applying translation, rotation, and scaling for object positioning and animation.
- **Colour, Materials, and Lighting:** Using colours, material properties, and lighting techniques to create the 3D environment.
- **Bezier Curves:** Creating curved geometric profiles and architectural elements.
- **Cohen–Sutherland Line Clipping:** Applying line-clipping techniques to selected rendering operations.
- **Animation and State-Based Rendering:** Managing vehicle movement, pedestrian animation, and traffic signal states.

## Technology Stack

| Technology | Purpose |
|---|---|
| Python 3 | Core programming language |
| PyOpenGL | Python interface for OpenGL |
| OpenGL | 3D graphics rendering |
| GLUT | Window management, input handling, and rendering loop |

## Installation and Setup

### Prerequisites

- Python 3.x
- PyOpenGL
- A compatible GLUT implementation
- An OpenGL-compatible graphics environment

### 1. Clone the Repository

```bash
git clone https://github.com/smkadija/Smart-City-Traffic-Visualizer.git
```

### 2. Navigate to the Project Directory

```bash
cd Smart-City-Traffic-Visualizer
```

### 3. Install Python Dependencies

```bash
pip install PyOpenGL PyOpenGL_accelerate
```

Make sure a compatible GLUT implementation is also installed and available on your system.

### 4. Run the Application

```bash
python urbanflow_3d.py
```

## Controls

| Key / Input | Action |
|---|---|
| `1` | Hero camera |
| `2` | Aerial camera |
| `3` | Street-level camera |
| `4` | Follow vehicle camera |
| `5` | Cinematic camera |
| `TAB` | Follow the next vehicle |
| `Q` | Change graphics quality |
| `N` | Toggle day/night |
| `T` | Automatic day/night cycle |
| `W` | Toggle rain and lightning |
| `A` | Switch adaptive/fixed traffic signals |
| `E` | Activate ambulance priority |
| `[` / `]` | Decrease/increase traffic density |
| `M` | Toggle minimap |
| `H` | Toggle help |
| `P` | Pause/resume |
| `R` | Reset simulation |
| `S` | Take screenshot |
| `ESC` | Exit application |
| Mouse drag / Arrow keys | Orbit camera |
| Mouse wheel / `PgUp` / `PgDn` | Zoom |

## Project Structure

```text
Smart-City-Traffic-Visualizer/
│
├── urbanflow_3d.py
├── README.md
│
├── day.png
├── night.png
├── rain.png
└── street.png
```

## Testing

The updated application was tested in a software-rendered OpenGL environment.

Development testing included:

- Rendering different environments and camera views.
- Checking keyboard and mouse interactions.
- Testing traffic and pedestrian simulation scenarios.
- Checking traffic signal behaviour and emergency vehicle priority.
- Running the application to check for runtime exceptions.

Performance and compatibility may vary depending on the system and graphics environment.

## Future Improvements

- More advanced vehicle routing and turning behaviour.
- Expanded pedestrian movement and interaction.
- Additional urban infrastructure and environmental details.
- Further rendering and performance optimization.
- More interactive traffic simulation controls.

## Learning Outcomes

Developing UrbanFlow provided practical experience in applying Computer Graphics concepts to an interactive 3D environment. It strengthened my understanding of geometric modelling, 3D transformations, lighting, animation, camera systems, and real-time visualization using Python and OpenGL.

---

**Project:** UrbanFlow – Smart City Traffic Visualizer (3D)  
**Category:** Computer Graphics | 3D Visualization | Traffic Simulation  
**Language:** Python  
**Graphics:** PyOpenGL | OpenGL | GLUT  

**Developer:** S. M. Kadija Munni

**GitHub Repository:** [Smart City Traffic Visualizer](https://github.com/smkadija/Smart-City-Traffic-Visualizer)
