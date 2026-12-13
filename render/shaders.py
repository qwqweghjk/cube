"""GLSL 着色器源码（OpenGL 3.3 core）。"""

VERTEX_SRC = """
#version 330 core
layout(location = 0) in vec3 a_pos;
layout(location = 1) in vec4 a_color;

uniform mat4 u_mvp;

out vec4 v_color;

void main()
{
    gl_Position = u_mvp * vec4(a_pos, 1.0);
    v_color = a_color;
}
"""

FRAGMENT_SRC = """
#version 330 core
in vec4 v_color;
out vec4 fragColor;

void main()
{
    fragColor = v_color;
}
"""


# =============================================================================
# 实体着色（块 + 贴纸）
# =============================================================================

SOLID_VERTEX_SRC = """
#version 330 core
layout(location = 0) in vec3 a_pos;
layout(location = 1) in vec3 a_normal;
layout(location = 2) in vec4 a_color;
layout(location = 3) in vec2 a_uv;

uniform mat4 u_mvp;

out vec3 v_normal;
out vec4 v_color;
out vec3 v_world;
out vec2 v_uv;

void main()
{
    v_normal = a_normal;
    v_color  = a_color;
    v_world  = a_pos;
    v_uv     = a_uv;
    gl_Position = u_mvp * vec4(a_pos, 1.0);
}
"""

SOLID_FRAGMENT_SRC = """
#version 330 core
in vec3 v_normal;
in vec4 v_color;
in vec3 v_world;
in vec2 v_uv;

uniform vec3  u_light_dir;    // 从物体指向光源
uniform vec3  u_camera_pos;
uniform float u_opacity;      // 整体不透明度（块用）
uniform float u_spec_strength;
uniform float u_shininess;
uniform float u_rim_strength;
uniform float u_grain_strength;
uniform float u_sticker_half;
uniform float u_sticker_radius;

out vec4 fragColor;

void main()
{
    vec3 N = normalize(v_normal);
    vec3 L = normalize(u_light_dir);
    vec3 V = normalize(u_camera_pos - v_world);
    vec3 H = normalize(L + V);

    float diff = max(dot(N, L), 0.0);
    float spec = pow(max(dot(N, H), 0.0), u_shininess);

    // 主光 + 环境光 + 一点补光，避免背光面全黑
    float ambient = 0.38;
    float fill    = 0.14 * max(dot(N, -L) * 0.5 + 0.5, 0.0);

    // 轮廓光：从侧后方勾出块和贴纸的边缘
    float rim = pow(1.0 - max(dot(N, V), 0.0), 2.6);
    vec3 rim_color = vec3(0.52, 0.70, 0.96) * rim * u_rim_strength;

    vec3 base = v_color.rgb;
    vec3 color = base * (ambient + 0.72 * diff + fill)
               + vec3(1.0) * spec * u_spec_strength
               + rim_color;

    // 轻量 Bloom：宽高光形成柔和泛光
    float broad = pow(max(dot(N, H), 0.0), 8.0);
    color += base * broad * 0.055;

    // 极淡的程序化颗粒，避免大面积纯色显得塑料感过重
    float grain = fract(
        sin(dot(v_world.xz * 9.0 + v_world.yy * 4.0,
                vec2(12.9898, 78.233))) * 43758.5453
    );
    color *= 0.985 + 0.015 * grain * u_grain_strength;

    float alpha = v_color.a * u_opacity;

    // 贴纸正面做圆角。块是深色，用颜色亮度区分。
    // 局部坐标由顶点属性给出，跟着贴纸本身旋转，不会随世界坐标错位。
    if (max(max(base.r, base.g), base.b) > 0.25
        && dot(N, V) > 0.2
        && abs(v_uv.x) <= 0.5
        && abs(v_uv.y) <= 0.5) {
        vec2 q = v_uv;
        float r = u_sticker_radius;
        vec2 d = abs(q) - vec2(u_sticker_half - r);
        float sd = length(max(d, vec2(0.0)))
                 + min(max(d.x, d.y), 0.0) - r;
        float mask = 1.0 - smoothstep(-0.010, 0.004, sd);
        if (mask <= 0.01) {
            discard;
        }
        // 圆角边缘轻微压暗，模拟接触阴影
        float edge = smoothstep(
            u_sticker_half - 0.055, u_sticker_half,
            max(abs(q.x), abs(q.y))
        );
        color *= 1.0 - 0.22 * edge;
        alpha *= mask;
    }

    fragColor = vec4(color, alpha);
}
"""


# =============================================================================
# 背景：竖向渐变 + 暗角
# =============================================================================

BACKGROUND_VERTEX_SRC = """
#version 330 core
out vec2 v_uv;

void main()
{
    // 一个覆盖全屏的大三角形，不需要顶点缓冲
    vec2 p = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2);
    v_uv = p;
    gl_Position = vec4(p * 2.0 - 1.0, 0.0, 1.0);
}
"""

BACKGROUND_FRAGMENT_SRC = """
#version 330 core
in vec2 v_uv;

uniform vec3  u_top;
uniform vec3  u_bottom;
uniform float u_aspect;

out vec4 fragColor;

void main()
{
    vec3 color = mix(u_bottom, u_top, v_uv.y);
    vec2 d = (v_uv - 0.5) * vec2(u_aspect, 1.0);
    float dist = length(d);
    // 中心柔光，像摄影棚背板
    color += vec3(0.055, 0.075, 0.105)
           * (1.0 - smoothstep(0.0, 0.62, dist));
    // 四周暗角
    float light = 1.0 - smoothstep(0.25, 0.85, dist);
    color *= mix(0.58, 1.0, light);
    fragColor = vec4(color, 1.0);
}
"""


# =============================================================================
# 魔方下方的柔和接触阴影
# =============================================================================

SHADOW_VERTEX_SRC = """
#version 330 core
uniform mat4  u_mvp;
uniform float u_z;

out vec2 v_uv;

void main()
{
    vec2 corners[6] = vec2[6](
        vec2(-1.0, -1.0), vec2(1.0, -1.0), vec2(1.0, 1.0),
        vec2(-1.0, -1.0), vec2(1.0, 1.0),  vec2(-1.0, 1.0)
    );
    vec2 uv = corners[gl_VertexID];
    v_uv = uv;
    gl_Position = u_mvp * vec4(uv * 2.7, u_z, 1.0);
}
"""

SHADOW_FRAGMENT_SRC = """
#version 330 core
in vec2 v_uv;
out vec4 fragColor;

void main()
{
    float r = length(v_uv);
    float alpha = (1.0 - smoothstep(0.05, 1.0, r)) * 0.42;
    fragColor = vec4(0.0, 0.0, 0.0, alpha);
}
"""


# =============================================================================
# 后处理：2x 超采样 + 轻量 SSAO / Bloom
# =============================================================================

POST_VERTEX_SRC = """
#version 330 core
out vec2 v_uv;

void main()
{
    vec2 p = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2);
    v_uv = p;
    gl_Position = vec4(p * 2.0 - 1.0, 0.0, 1.0);
}
"""

POST_FRAGMENT_SRC = """
#version 330 core
in vec2 v_uv;

uniform sampler2D u_scene;
uniform vec2      u_texel;

out vec4 fragColor;

float lum(vec3 c)
{
    return dot(c, vec3(0.2126, 0.7152, 0.0722));
}

void main()
{
    // 4 点降采样，相当于 2x SSAA
    vec2 o = u_texel * 0.5;
    vec3 c = (
        texture(u_scene, v_uv + vec2(-o.x, -o.y)).rgb +
        texture(u_scene, v_uv + vec2( o.x, -o.y)).rgb +
        texture(u_scene, v_uv + vec2(-o.x,  o.y)).rgb +
        texture(u_scene, v_uv + vec2( o.x,  o.y)).rgb
    ) * 0.25;

    // 颜色边缘近似 AO：相邻像素亮度差越大，越压暗
    vec2 r = u_texel * 2.2;
    vec3 n =
        texture(u_scene, v_uv + vec2(-r.x, 0.0)).rgb +
        texture(u_scene, v_uv + vec2( r.x, 0.0)).rgb +
        texture(u_scene, v_uv + vec2(0.0, -r.y)).rgb +
        texture(u_scene, v_uv + vec2(0.0,  r.y)).rgb;
    n *= 0.25;
    float edge = max(0.0, lum(c) - lum(n));
    float ao = 1.0 - clamp(edge * 2.3, 0.0, 0.22);
    c *= ao;

    // 轻量 Bloom：亮部向四周柔化
    vec3 glow = vec3(0.0);
    float radius = 8.0;
    for (int i = 0; i < 8; ++i) {
        float a = float(i) * 0.785398;
        vec2 dir = vec2(cos(a), sin(a)) * u_texel * radius;
        vec3 s = texture(u_scene, v_uv + dir).rgb;
        float b = max(lum(s) - 0.72, 0.0);
        glow += s * b;
    }
    c += glow * 0.035 * vec3(0.72, 0.86, 1.0);

    fragColor = vec4(c, 1.0);
}
"""
