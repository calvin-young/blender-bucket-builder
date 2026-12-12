import bpy
st = bpy.context.scene.bucket_builder
st.pack_quality = 100
st.pack_max_density = 10.0
st.pack_preset = 'QUALITY'
st.pack_effort = 'STANDARD'
st.pack_minutes = 3.0
st.pack_overflow = True
