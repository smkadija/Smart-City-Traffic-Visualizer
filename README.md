# UrbanFlow – Smart City Traffic Visualizer (3D)

**An Interactive 3D Smart City Traffic Simulation Using Python and OpenGL**

UrbanFlow is a 3D smart city traffic visualization project developed using Python, PyOpenGL, and GLUT. It presents an interactive urban environment featuring animated vehicles, traffic signals, pedestrians, city infrastructure, and dynamic environmental effects.

This project is an advanced 3D redesign of my original Computer Graphics project, focusing on 3D scene construction, object transformations, animation, lighting, and interactive visualization.

## Key Features

### 1. Procedural 3D City Environment
- Multiple building styles, including glass towers, residential buildings, offices, commercial structures, and low-rise buildings.
- Procedurally generated architectural details and illuminated windows.
- Multiple city districts, including residential, commercial, business, and park areas.
- Trees, hedges, streetlights, benches, bus shelters, signs, billboards, and other urban elements.

### 2. Roads and City Infrastructure
- Detailed four-way road intersection.
- Flyover with supporting pillars, parapets, and street lighting.
- Zebra crossings, lane markings, turn arrows, and parking bays.
- Road medians, kerbs, tactile paving, and yellow box-junction markings.
- Pedestrian facilities and urban street furniture.

### 3. Animated Traffic Simulation
- Multiple vehicle types, including sedans, hatchbacks, buses, trucks, and ambulances.
- Animated vehicle movement and rotating wheels.
- Detailed vehicle components, including windows, bumpers, mirrors, headlights, and wheel rims.
- Traffic signal management and emergency vehicle priority handling.

### 4. Pedestrian and Park Environment
- Animated pedestrians with moving limbs.
- Pedestrian crossing activity.
- Landscaped park with pathways, flowerbeds, trees, and a fountain.
- Additional elements such as pergolas and benches.

### 5. Dynamic Environment and Visual Effects
- Day and night environments.
- Dynamic lighting and illuminated buildings.
- Vehicle headlights and lighting effects.
- Rain and lightning effects.
- Fog, reflections, and shadow effects.
- Sky environment featuring sun and moon elements.

### 6. Interactive Camera System

UrbanFlow provides five camera modes:

| Key | Camera Mode |
|---|---|
| `1` | Hero View |
| `2` | Aerial View |
| `3` | Street View |
| `4` | Follow View |
| `5` | Cinematic View |

Additional camera features include smooth transitions, an introductory camera movement, and scene-aware positioning.

### 7. Graphics Quality Settings

Press `Q` to cycle through the available graphics quality settings:

- High
- Medium
- Low

## Computer Graphics Concepts and Techniques

The project demonstrates the practical application of the following Computer Graphics concepts:

- **3D Geometric Primitives:** Constructing buildings, roads, vehicles, trees, and other objects using geometric primitives.
- **3D Transformations:** Translation, rotation, and scaling for object positioning and animation.
- **Colour, Materials, and Lighting:** Applying colours, material properties, and lighting effects to create the visual environment.
- **Bezier Curves:** Creating curved geometric profiles and architectural elements.
- **Cohen–Sutherland Line Clipping:** Implementing line clipping for selected rendering operations.
- **Animation and State-Based Rendering:** Managing vehicle movement, pedestrian animation, and changing traffic signal states.

## Technology Stack

| Technology | Purpose |
|---|---|
| Python | Core programming language |
| PyOpenGL | Python interface for OpenGL |
| OpenGL | 3D graphics rendering |
| GLUT | Window management, input handling, and rendering loop |

## Installation and Setup

### Prerequisites

- Python 3.x
- PyOpenGL
- PyOpenGL_accelerate
- GLUT or a compatible GLUT implementation
- An OpenGL-compatible graphics environment

### Step 1: Clone the Repository

```bash
git clone https://github.com/smkadija/Smart-City-Traffic-Visualizer.git
```

### Step 2: Navigate to the Project Directory

```bash
cd Smart-City-Traffic-Visualizer
```

### Step 3: Install Dependencies

```bash
pip install PyOpenGL PyOpenGL_accelerate
```

Make sure a compatible GLUT implementation is installed and available on your system.

### Step 4: Run the Application

```bash
python urbanflow_3d.py
```

## Project Structure

```text
Smart-City-Traffic-Visualizer/
│
├── urbanflow_3d.py
├── README.md
└── ...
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

**Project Name:** UrbanFlow – Smart City Traffic Visualizer (3D)  
**Project Category:** Computer Graphics | 3D Visualization | Traffic Simulation  
**Programming Language:** Python  
**Graphics Library:** PyOpenGL / OpenGL / GLUT

**Developer:** S. M. Kadija Munni

**Repository:** https://github.com/smkadija/Smart-City-Traffic-Visualizer
