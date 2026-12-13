"""渲染层：只认 Qt + OpenGL，不参与任何魔方逻辑计算。

camera.py     轨道相机（任意视角、可缩放、标准视角）
glconst.py    OpenGL 常量
shaders.py    GLSL 源码
primitives.py 把坐标轴 / 槽位展开成线段顶点数组
gl_widget.py  QOpenGLWidget 视图（VAO + VBO + 着色器 + QPainter 文字）
"""
