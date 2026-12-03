# The MuMu 6.8.18 location command was checked against Android GPS output.
# Its input behaves as BD09. Keep route geometry in WGS84 internally.
function New-GeoPoint([double]$lon, [double]$lat) {
    return [pscustomobject]@{ longitude=$lon; latitude=$lat }
}

function Convert-Wgs84ToGcj02([double]$lon, [double]$lat) {
    if ($lon -lt 72.004 -or $lon -gt 137.8347 -or $lat -lt 0.8293 -or $lat -gt 55.8271) {
        return New-GeoPoint $lon $lat
    }
    $pi = [Math]::PI; $x=$lon-105.0; $y=$lat-35.0
    $dLat = -100.0+2.0*$x+3.0*$y+0.2*$y*$y+0.1*$x*$y+0.2*[Math]::Sqrt([Math]::Abs($x))
    $dLat += (20.0*[Math]::Sin(6.0*$x*$pi)+20.0*[Math]::Sin(2.0*$x*$pi))*2.0/3.0
    $dLat += (20.0*[Math]::Sin($y*$pi)+40.0*[Math]::Sin($y*$pi/3.0))*2.0/3.0
    $dLat += (160.0*[Math]::Sin($y*$pi/12.0)+320.0*[Math]::Sin($y*$pi/30.0))*2.0/3.0
    $dLon = 300.0+$x+2.0*$y+0.1*$x*$x+0.1*$x*$y+0.1*[Math]::Sqrt([Math]::Abs($x))
    $dLon += (20.0*[Math]::Sin(6.0*$x*$pi)+20.0*[Math]::Sin(2.0*$x*$pi))*2.0/3.0
    $dLon += (20.0*[Math]::Sin($x*$pi)+40.0*[Math]::Sin($x*$pi/3.0))*2.0/3.0
    $dLon += (150.0*[Math]::Sin($x*$pi/12.0)+300.0*[Math]::Sin($x*$pi/30.0))*2.0/3.0
    $rad=$lat*$pi/180.0
    $magic=1.0-0.006693421622965943*[Math]::Pow([Math]::Sin($rad),2)
    $squareRoot=[Math]::Sqrt($magic)
    $dLat=$dLat*180.0/((6378245.0*(1.0-0.006693421622965943))/($magic*$squareRoot)*$pi)
    $dLon=$dLon*180.0/(6378245.0/$squareRoot*[Math]::Cos($rad)*$pi)
    return New-GeoPoint ($lon+$dLon) ($lat+$dLat)
}

function Convert-Gcj02ToWgs84([double]$lon, [double]$lat) {
    $wLon=$lon; $wLat=$lat
    for ($round=0; $round -lt 8; $round++) {
        $g=Convert-Wgs84ToGcj02 $wLon $wLat
        $wLon-=$g.longitude-$lon; $wLat-=$g.latitude-$lat
    }
    return New-GeoPoint $wLon $wLat
}

function Convert-Gcj02ToBd09([double]$lon, [double]$lat) {
    $xp=[Math]::PI*3000.0/180.0
    $z=[Math]::Sqrt($lon*$lon+$lat*$lat)+0.00002*[Math]::Sin($lat*$xp)
    $theta=[Math]::Atan2($lat,$lon)+0.000003*[Math]::Cos($lon*$xp)
    return New-GeoPoint ($z*[Math]::Cos($theta)+0.0065) ($z*[Math]::Sin($theta)+0.006)
}

function Convert-Bd09ToGcj02([double]$lon, [double]$lat) {
    $xp=[Math]::PI*3000.0/180.0; $x=$lon-0.0065; $y=$lat-0.006
    $z=[Math]::Sqrt($x*$x+$y*$y)-0.00002*[Math]::Sin($y*$xp)
    $theta=[Math]::Atan2($y,$x)-0.000003*[Math]::Cos($x*$xp)
    return New-GeoPoint ($z*[Math]::Cos($theta)) ($z*[Math]::Sin($theta))
}

function Convert-ToWgs84Point([double]$lon, [double]$lat, [string]$datum) {
    switch ($datum) {
        'GCJ02' { return Convert-Gcj02ToWgs84 $lon $lat }
        'BD09' { $g=Convert-Bd09ToGcj02 $lon $lat; return Convert-Gcj02ToWgs84 $g.longitude $g.latitude }
        default { return New-GeoPoint $lon $lat }
    }
}

function Convert-Wgs84ToMuMuPoint([double]$lon, [double]$lat) {
    $g=Convert-Wgs84ToGcj02 $lon $lat
    return Convert-Gcj02ToBd09 $g.longitude $g.latitude
}
